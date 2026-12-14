using System;
using System.Collections.Concurrent;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using ResearchAvatarAgent.Avatar;
using UnityEngine;

namespace ResearchAvatarAgent.Api
{
    /// <summary>
    /// Native .NET ClientWebSocket client for `/api/v1/ws?client_id=...`.
    /// Receives frames on a background async loop and marshals all parsing, AvatarControlEventConsumer
    /// deduplication/expiry checks, and Unity callbacks onto the Unity main thread inside Update().
    /// </summary>
    public sealed class TeachingRunWebSocketClient : MonoBehaviour
    {
        private const int MaxInboundMessageBytes = 256 * 1024;

        private readonly struct InboundEnvelope
        {
            public readonly int Generation;
            public readonly bool IsDisconnect;
            public readonly string RawJson;
            public readonly string DisconnectReason;

            public InboundEnvelope(int generation, string rawJson)
            {
                Generation = generation;
                IsDisconnect = false;
                RawJson = rawJson;
                DisconnectReason = null;
            }

            public static InboundEnvelope Disconnected(int generation, string reason)
            {
                return new InboundEnvelope(generation, isDisconnect: true, reason: reason);
            }

            private InboundEnvelope(int generation, bool isDisconnect, string reason)
            {
                Generation = generation;
                IsDisconnect = isDisconnect;
                RawJson = null;
                DisconnectReason = reason;
            }
        }

        [Header("Connection")]
        [SerializeField]
        private string serverBaseUrl = ApiConfig.DefaultServerBaseUrl;

        [SerializeField]
        [Tooltip("Lowercase client workspace ID appended as ?client_id=...")]
        private string clientId = ApiConfig.DefaultClientId;

        [SerializeField, Min(1)]
        private int connectTimeoutSeconds = 10;

        [SerializeField]
        private bool autoResumeOnReconnect = true;

        [Header("Presentation Targets (Optional)")]
        [SerializeField]
        private TeachingAvatarBridge avatarBridge;

        [SerializeField]
        private VrmExpressionController expressionController;

        [SerializeField]
        private VrmActionController actionController;

        private readonly ConcurrentQueue<InboundEnvelope> inboundQueue = new ConcurrentQueue<InboundEnvelope>();
        private readonly SemaphoreSlim sendGate = new SemaphoreSlim(1, 1);
        private readonly AvatarControlEventConsumer avatarControlConsumer = new AvatarControlEventConsumer();

        private ClientWebSocket webSocket;
        private CancellationTokenSource socketCts;
        private int connectionGeneration;
        private string activeRunId;
        private int lastSequence;
        private bool isConnected;
        private bool isConnecting;
        private bool isClosingIntentionally;
        private volatile bool isDestroyed;

        public bool IsConnected => isConnected && webSocket != null && webSocket.State == WebSocketState.Open;
        public string ActiveRunId => activeRunId;
        public int LastSequence => lastSequence;

        public string ClientId
        {
            get => string.IsNullOrWhiteSpace(clientId) ? ApiConfig.DefaultClientId : clientId.Trim().ToLowerInvariant();
            set => clientId = string.IsNullOrWhiteSpace(value) ? ApiConfig.DefaultClientId : value.Trim().ToLowerInvariant();
        }

        public event Action<TeachingStreamFrame> OnFrameReceived;
        public event Action<string> OnAssistantDelta;
        public event Action<AvatarControlDispatchResult> OnAvatarControlDispatched;
        public event Action<string, string> OnErrorReceived;
        public event Action<bool> OnConnectionStateChanged;

        private void Awake()
        {
            if (avatarBridge == null)
            {
                avatarBridge = GetComponent<TeachingAvatarBridge>();
            }

            if (expressionController == null)
            {
                expressionController = GetComponent<VrmExpressionController>();
            }

            if (actionController == null)
            {
                actionController = GetComponent<VrmActionController>();
            }
        }

        public void BindAvatarBridge(TeachingAvatarBridge bridge)
        {
            avatarBridge = bridge;
        }

        /// <summary>
        /// Clears tracked active Run resume state (activeRunId and lastSequence).
        /// Call when intentionally abandoning a disconnected Run before starting a new turn so
        /// autoResumeOnReconnect does not replay stale frames alongside the new message.
        /// </summary>
        public void ClearActiveRunState()
        {
            activeRunId = null;
            lastSequence = 0;
        }

        public async Task ConnectAsync()
        {
            if (isDestroyed || isConnecting || IsConnected)
            {
                return;
            }

            isConnecting = true;
            DisposeSocketResources();
            isClosingIntentionally = false;
            var generation = Interlocked.Increment(ref connectionGeneration);

            var wsUrl = ApiConfig.BuildWebSocketUrl(serverBaseUrl, ClientId);
            var socket = new ClientWebSocket();
            var lifetimeCts = new CancellationTokenSource();
            using var connectCts = CancellationTokenSource.CreateLinkedTokenSource(lifetimeCts.Token);
            connectCts.CancelAfter(TimeSpan.FromSeconds(Mathf.Max(1, connectTimeoutSeconds)));

            webSocket = socket;
            socketCts = lifetimeCts;

            try
            {
                await socket.ConnectAsync(new Uri(wsUrl), connectCts.Token);
            }
            catch (Exception)
            {
                isConnecting = false;
                DisposeSocketResources();
                throw;
            }

            isConnecting = false;
            if (isDestroyed || this == null || Volatile.Read(ref connectionGeneration) != generation)
            {
                DisposeSocketResources();
                return;
            }

            isConnected = true;
            OnConnectionStateChanged?.Invoke(true);

            // Capture value-type CancellationToken before scheduling Task.Run so teardown cannot
            // cause the background lambda to dereference a disposed CancellationTokenSource.
            var receiveToken = lifetimeCts.Token;
            _ = Task.Run(() => ReceiveLoopAsync(socket, generation, receiveToken));

            if (autoResumeOnReconnect && !string.IsNullOrWhiteSpace(activeRunId))
            {
                await ResumeRunAsync(activeRunId, lastSequence);
            }
        }

        public async Task DisconnectAsync()
        {
            isClosingIntentionally = true;
            var socket = webSocket;
            if (socket != null && socket.State == WebSocketState.Open)
            {
                try
                {
                    using var closeCts = new CancellationTokenSource(TimeSpan.FromSeconds(2));
                    await socket.CloseAsync(
                        WebSocketCloseStatus.NormalClosure,
                        "Client disconnecting",
                        closeCts.Token
                    );
                }
                catch (Exception)
                {
                    // Best-effort close; resources are disposed unconditionally below.
                }
            }

            DisposeSocketResources();
            if (this != null && isConnected)
            {
                isConnected = false;
                OnConnectionStateChanged?.Invoke(false);
            }
        }

        public async Task SendMessageAsync(string sessionId, string content)
        {
            if (string.IsNullOrWhiteSpace(sessionId))
            {
                throw new ArgumentException("Session ID must not be blank.", nameof(sessionId));
            }

            if (string.IsNullOrWhiteSpace(content))
            {
                throw new ArgumentException("Message content must not be blank.", nameof(content));
            }

            if (!IsConnected)
            {
                throw new InvalidOperationException("Teaching WebSocket is not connected.");
            }

            var previousRunId = activeRunId;
            var previousSequence = lastSequence;
            activeRunId = null;
            lastSequence = 0;
            try
            {
                await SendJsonCommandAsync(new WsSendMessageCommand(sessionId.Trim(), content.Trim()));
            }
            catch (Exception)
            {
                if (activeRunId == null)
                {
                    activeRunId = previousRunId;
                    lastSequence = previousSequence;
                }

                throw;
            }
        }

        public async Task CancelRunAsync(string runId = null)
        {
            var targetRunId = string.IsNullOrWhiteSpace(runId) ? activeRunId : runId.Trim();
            if (string.IsNullOrWhiteSpace(targetRunId))
            {
                throw new InvalidOperationException("No active Run ID is available to cancel.");
            }

            await SendJsonCommandAsync(new WsCancelRunCommand(targetRunId));
        }

        public async Task ResumeRunAsync(string runId, int afterSequence = 0, int limit = 100)
        {
            if (string.IsNullOrWhiteSpace(runId))
            {
                throw new ArgumentException("Run ID must not be blank.", nameof(runId));
            }

            await SendJsonCommandAsync(new WsResumeRunCommand(runId.Trim(), afterSequence, limit));
        }

        private void Update()
        {
            // Drain background-thread WebSocket frames on the Unity main thread.
            var currentGeneration = Volatile.Read(ref connectionGeneration);
            while (inboundQueue.TryDequeue(out var envelope))
            {
                if (envelope.Generation != currentGeneration)
                {
                    continue;
                }

                if (envelope.IsDisconnect)
                {
                    HandleMainThreadDisconnect(envelope.DisconnectReason);
                    continue;
                }

                HandleMainThreadJsonFrame(envelope.RawJson);
            }
        }

        private void OnDisable()
        {
            CleanupForTeardown();
        }

        private void OnDestroy()
        {
            isDestroyed = true;
            CleanupForTeardown();
            sendGate.Dispose();
        }

        private void HandleMainThreadJsonFrame(string rawJson)
        {
            if (!TeachingStreamParser.TryParse(rawJson, out var frame, out var parseError))
            {
                OnErrorReceived?.Invoke("invalid_frame", parseError);
                return;
            }

            if (frame.Type == RunStreamEventTypes.Error)
            {
                OnFrameReceived?.Invoke(frame);
                OnErrorReceived?.Invoke(frame.ErrorCode, frame.ErrorMessage);
                return;
            }

            if (frame.Type == RunStreamEventTypes.ReplayComplete)
            {
                OnFrameReceived?.Invoke(frame);
                if (frame.HasMore && !string.IsNullOrWhiteSpace(frame.RunId))
                {
                    if (string.Equals(frame.RunId, activeRunId, StringComparison.Ordinal))
                    {
                        lastSequence = Math.Max(lastSequence, frame.LastSequence);
                    }

                    // Always page from this replay_complete's own last_sequence, never cross-Run state.
                    _ = ResumePageSafeAsync(frame.RunId, frame.LastSequence);
                }

                return;
            }

            if (!string.IsNullOrWhiteSpace(frame.RunId))
            {
                if (!string.Equals(frame.RunId, activeRunId, StringComparison.Ordinal))
                {
                    activeRunId = frame.RunId;
                    lastSequence = 0;
                }

                if (frame.Sequence.HasValue)
                {
                    lastSequence = Math.Max(lastSequence, frame.Sequence.Value);
                }

                if (RunStreamEventTypes.IsTerminal(frame.Type))
                {
                    activeRunId = null;
                }
            }

            if (frame.Type == RunStreamEventTypes.AssistantDelta && !string.IsNullOrEmpty(frame.DeltaText))
            {
                OnAssistantDelta?.Invoke(frame.DeltaText);
            }
            else if (frame.Type == RunStreamEventTypes.AvatarControl)
            {
                var dispatch = avatarControlConsumer.Consume(frame.AvatarControl);
                if (dispatch.Accepted)
                {
                    ApplyDispatchedControl(dispatch);
                }

                OnAvatarControlDispatched?.Invoke(dispatch);
            }

            OnFrameReceived?.Invoke(frame);
        }

        private void ApplyDispatchedControl(AvatarControlDispatchResult dispatch)
        {
            if (avatarBridge != null)
            {
                avatarBridge.ApplyAvatarControlDispatch(dispatch);
                return;
            }

            if (dispatch.ResolvedControl == null)
            {
                return;
            }

            if (dispatch.ShouldApplyExpression && expressionController != null)
            {
                expressionController.ApplyControl(dispatch.ResolvedControl);
            }

            if (dispatch.ShouldApplyAction && actionController != null)
            {
                actionController.ApplyControl(dispatch.ResolvedControl);
            }
        }

        private void HandleMainThreadDisconnect(string reason)
        {
            if (isConnected)
            {
                isConnected = false;
                OnConnectionStateChanged?.Invoke(false);
            }

            if (!isClosingIntentionally && !string.IsNullOrWhiteSpace(reason))
            {
                OnErrorReceived?.Invoke("socket_disconnected", reason);
            }
        }

        private async Task ResumePageSafeAsync(string runId, int afterSeq)
        {
            try
            {
                await ResumeRunAsync(runId, afterSeq);
            }
            catch (Exception error)
            {
                if (this != null)
                {
                    OnErrorReceived?.Invoke("resume_failed", error.Message);
                }
            }
        }

        private async Task SendJsonCommandAsync(object command)
        {
            if (isDestroyed || this == null)
            {
                throw new InvalidOperationException("Teaching WebSocket client has been destroyed.");
            }

            var socket = webSocket;
            var cts = socketCts;
            if (socket == null || cts == null || socket.State != WebSocketState.Open)
            {
                throw new InvalidOperationException("Teaching WebSocket is not connected.");
            }

            // Snapshot value-type CancellationToken once so concurrent DisposeSocketResources()
            // cannot trigger ObjectDisposedException on cts.Token during await points.
            CancellationToken token;
            try
            {
                token = cts.Token;
            }
            catch (ObjectDisposedException)
            {
                throw new InvalidOperationException("Teaching WebSocket is not connected.");
            }

            var bytes = Encoding.UTF8.GetBytes(JsonUtility.ToJson(command));
            var acquired = false;
            try
            {
                await sendGate.WaitAsync(token);
                acquired = true;
            }
            catch (ObjectDisposedException)
            {
                return;
            }

            try
            {
                if (isDestroyed || this == null)
                {
                    return;
                }

                if (token.IsCancellationRequested || socket.State != WebSocketState.Open)
                {
                    throw new InvalidOperationException("Teaching WebSocket is not connected.");
                }

                await socket.SendAsync(
                    new ArraySegment<byte>(bytes),
                    WebSocketMessageType.Text,
                    endOfMessage: true,
                    token
                );
            }
            finally
            {
                if (acquired && !isDestroyed)
                {
                    try
                    {
                        sendGate.Release();
                    }
                    catch (ObjectDisposedException)
                    {
                        // Component was destroyed while sending.
                    }
                }
            }
        }

        private async Task ReceiveLoopAsync(ClientWebSocket socket, int generation, CancellationToken token)
        {
            var buffer = new byte[4096];
            try
            {
                using var messageBuffer = new MemoryStream();
                while (!token.IsCancellationRequested && socket.State == WebSocketState.Open)
                {
                    messageBuffer.SetLength(0);
                    WebSocketReceiveResult result;
                    do
                    {
                        result = await socket.ReceiveAsync(new ArraySegment<byte>(buffer), token);
                        if (result.MessageType == WebSocketMessageType.Close)
                        {
                            if (!token.IsCancellationRequested)
                            {
                                inboundQueue.Enqueue(
                                    InboundEnvelope.Disconnected(generation, "Server closed WebSocket.")
                                );
                            }
                            return;
                        }

                        if (messageBuffer.Length + result.Count > MaxInboundMessageBytes)
                        {
                            if (!token.IsCancellationRequested)
                            {
                                inboundQueue.Enqueue(
                                    InboundEnvelope.Disconnected(
                                        generation,
                                        "Inbound WebSocket frame exceeded size limit."
                                    )
                                );
                            }
                            return;
                        }

                        if (result.Count > 0)
                        {
                            messageBuffer.Write(buffer, 0, result.Count);
                        }
                    }
                    while (!result.EndOfMessage);

                    if (result.MessageType == WebSocketMessageType.Text && !token.IsCancellationRequested)
                    {
                        var json = Encoding.UTF8.GetString(
                            messageBuffer.GetBuffer(),
                            0,
                            (int)messageBuffer.Length
                        );
                        inboundQueue.Enqueue(new InboundEnvelope(generation, json));
                    }
                }
            }
            catch (OperationCanceledException)
            {
                // Expected on OnDisable / OnDestroy / DisconnectAsync.
            }
            catch (Exception error)
            {
                if (token.IsCancellationRequested)
                {
                    return;
                }

                inboundQueue.Enqueue(InboundEnvelope.Disconnected(generation, error.Message));
            }
        }

        private void CleanupForTeardown()
        {
            isClosingIntentionally = true;
            isConnecting = false;
            isConnected = false;
            DisposeSocketResources();
            while (inboundQueue.TryDequeue(out _))
            {
            }
        }

        private void DisposeSocketResources()
        {
            Interlocked.Increment(ref connectionGeneration);

            var cts = Interlocked.Exchange(ref socketCts, null);
            if (cts != null)
            {
                try
                {
                    cts.Cancel();
                }
                catch (ObjectDisposedException)
                {
                }

                cts.Dispose();
            }

            var socket = Interlocked.Exchange(ref webSocket, null);
            if (socket != null)
            {
                try
                {
                    socket.Abort();
                }
                catch (Exception)
                {
                }

                socket.Dispose();
            }
        }
    }
}
