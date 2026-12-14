using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using ResearchAvatarAgent.Api;
using ResearchAvatarAgent.Avatar;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace ResearchAvatarAgent.UI
{
    /// <summary>
    /// Zero-config runtime controller for the Teaching Control panel.
    /// Auto-wires TeachingApiClient, TeachingAvatarBridge, TeachingRunWebSocketClient, and the
    /// scene VrmAvatarLoader's expression/action controllers so existing DemoUIRoot scenes work
    /// immediately on Play across Teaching (HTTP), Teaching (WS), and Legacy (/unity/chat) modes.
    /// </summary>
    public sealed class TeachingPanelController : MonoBehaviour
    {
        private const string DefaultCourseId = "gojuon-en";
        private const string DefaultLessonId = "hiragana-vowels";

        private enum ChatMode
        {
            TeachingHttp = 0,
            TeachingWebSocket = 1,
            LegacyUnityChat = 2,
        }

        private readonly struct LessonOption
        {
            public readonly string CourseId;
            public readonly string LessonId;

            public LessonOption(string courseId, string lessonId)
            {
                CourseId = courseId;
                LessonId = lessonId;
            }

            public string DisplayLabel => $"{CourseId} / {LessonId}";
        }

        private static readonly string[] ModeLabels =
        {
            "Teaching (HTTP)",
            "Teaching (WS)",
            "Legacy (/unity/chat)",
        };

        [SerializeField]
        private TMP_Dropdown modeDropdown;

        [SerializeField]
        private TMP_Dropdown lessonDropdown;

        [SerializeField]
        private Button bindButton;

        [SerializeField]
        private Button previewButton;

        [SerializeField]
        private Button waveButton;

        [SerializeField]
        private Button resetButton;

        [SerializeField]
        private Button cancelButton;

        [SerializeField]
        private TMP_Text statusText;

        private readonly List<LessonOption> lessonOptions = new();

        private ChatPanelController chatPanel;
        private TeachingApiClient apiClient;
        private TeachingAvatarBridge avatarBridge;
        private TeachingRunWebSocketClient wsClient;
        private VrmAvatarLoader sceneAvatarLoader;
        private VrmExpressionController expressionController;
        private VrmActionController actionController;

        private ChatMode activeMode = ChatMode.TeachingHttp;
        private LessonOption selectedLesson = new(DefaultCourseId, DefaultLessonId);
        private string boundLessonLabel = "unbound";
        private string lastPresentationSummary = "neutral / idle (0.00, 0ms, fb=none)";
        private string statusNote = "Ready";
        private bool isOperationBusy;
        private bool isWsRunActive;
        private string activeWsRunId;
        private bool isUiBound;
        private bool listenersRegistered;
        private bool isDestroyed;

        public void Bind(
            TMP_Dropdown mode,
            TMP_Dropdown lesson,
            Button bind,
            Button preview,
            Button reset,
            Button cancel,
            TMP_Text status,
            Button wave = null
        )
        {
            modeDropdown = mode;
            lessonDropdown = lesson;
            bindButton = bind;
            previewButton = preview;
            waveButton = wave;
            resetButton = reset;
            cancelButton = cancel;
            statusText = status;

            EnsureRuntimeComponents();
            InitializeUiIfBound();
            if (isActiveAndEnabled)
            {
                RegisterListeners();
            }
        }

        private void Awake()
        {
            EnsureRuntimeComponents();
            InitializeUiIfBound();
        }

        private void OnEnable()
        {
            EnsureRuntimeComponents();
            RegisterListeners();
        }

        private void OnDisable()
        {
            UnregisterListeners();
            if (isOperationBusy || isWsRunActive)
            {
                isOperationBusy = false;
                isWsRunActive = false;
                activeWsRunId = null;
                chatPanel?.SetBusy(false);
            }
        }

        private void OnDestroy()
        {
            isDestroyed = true;
            UnregisterListeners();
        }

        private async void Start()
        {
            if (!HasCompleteUiReferences())
            {
                Debug.LogError("Teaching control panel UI references are incomplete.", this);
                enabled = false;
                return;
            }

            InitializeUiIfBound();
            RegisterListeners();
            TryBindSceneAvatar();
            statusNote = "Loading course catalog...";
            RefreshUiState();

            try
            {
                var catalog = await apiClient.ListCoursesAsync();
                if (this == null || isDestroyed)
                {
                    return;
                }

                PopulateLessons(catalog.courses);
                avatarBridge.SetLessonSelection(
                    selectedLesson.CourseId,
                    selectedLesson.LessonId,
                    clearSession: false
                );
                statusNote = $"Loaded {lessonOptions.Count} lesson(s). Ready.";
            }
            catch (Exception error)
            {
                if (this == null || isDestroyed)
                {
                    return;
                }

                // Server may not be started yet; degrade cleanly to default kana lesson.
                PopulateLessons(null);
                statusNote = $"Catalog offline ({ShortError(error.Message)}); using default.";
                Debug.LogWarning($"TeachingPanelController: could not load courses: {error.Message}", this);
            }

            RefreshUiState();
        }

        private bool HandleExternalChatMessage(string message)
        {
            if (activeMode == ChatMode.LegacyUnityChat)
            {
                // Return false so ChatPanelController executes its legacy UnityChatClient path.
                return false;
            }

            if (isOperationBusy || isWsRunActive)
            {
                return true;
            }

            if (activeMode == ChatMode.TeachingHttp)
            {
                _ = SendHttpTeachingTurnAsync(message);
                return true;
            }

            _ = SendWsTeachingTurnAsync(message);
            return true;
        }

        private async Task SendHttpTeachingTurnAsync(string message)
        {
            isOperationBusy = true;
            chatPanel?.SetBusy(true);
            chatPanel?.AppendMessage("You", message);
            statusNote = "Sending HTTP teaching turn...";
            RefreshUiState();

            try
            {
                TryBindSceneAvatar();
                if (string.IsNullOrWhiteSpace(avatarBridge.ActiveSessionId))
                {
                    var bound = await avatarBridge.EnsureSessionReadyAsync();
                    if (this == null || isDestroyed || bound == null)
                    {
                        return;
                    }

                    boundLessonLabel = $"{bound.course_id}/{bound.lesson_id}";
                }

                var response = await avatarBridge.SendTeachingTurnAsync(message);
                if (this == null || isDestroyed || response == null)
                {
                    return;
                }

                // Append plain text reply only; never mix avatar control JSON into chat history.
                chatPanel?.AppendMessage("Teacher", response.reply);
                lastPresentationSummary = FormatControlSummary(
                    response.avatar,
                    response.NormalizedFallbackReason,
                    droppedReason: null
                );
                statusNote = $"HTTP turn completed ({ShortId(response.run_id)}).";
            }
            catch (Exception error)
            {
                if (this == null || isDestroyed)
                {
                    return;
                }

                chatPanel?.AppendMessage("System", $"Teaching HTTP failed: {error.Message}");
                statusNote = $"HTTP error: {ShortError(error.Message)}";
                Debug.LogException(error, this);
            }
            finally
            {
                if (this != null && !isDestroyed)
                {
                    isOperationBusy = false;
                    chatPanel?.SetBusy(false, focusInputWhenIdle: true);
                    RefreshUiState();
                }
            }
        }

        private async Task SendWsTeachingTurnAsync(string message)
        {
            isWsRunActive = true;
            activeWsRunId = null;
            chatPanel?.SetBusy(true);
            chatPanel?.AppendMessage("You", message);
            statusNote = "Starting WS teaching turn...";
            RefreshUiState();

            try
            {
                TryBindSceneAvatar();
                if (string.IsNullOrWhiteSpace(avatarBridge.ActiveSessionId))
                {
                    var bound = await avatarBridge.EnsureSessionReadyAsync();
                    if (this == null || isDestroyed)
                    {
                        return;
                    }

                    if (bound == null)
                    {
                        statusNote = "Session binding did not complete.";
                        FinishWsRunBusyState();
                        return;
                    }

                    boundLessonLabel = $"{bound.course_id}/{bound.lesson_id}";
                }

                wsClient.ClientId = apiClient.ClientId;
                if (!wsClient.IsConnected)
                {
                    // Clear any abandoned Run state before reconnecting so autoResumeOnReconnect
                    // does not replay stale frames concurrently with this new turn.
                    wsClient.ClearActiveRunState();
                    statusNote = "Connecting teaching WebSocket...";
                    RefreshUiState();
                    await wsClient.ConnectAsync();
                    if (this == null || isDestroyed)
                    {
                        return;
                    }
                }

                await wsClient.SendMessageAsync(avatarBridge.ActiveSessionId, message);
                if (this == null || isDestroyed)
                {
                    return;
                }

                statusNote = "Streaming teaching response...";
                RefreshUiState();
            }
            catch (Exception error)
            {
                if (this == null || isDestroyed)
                {
                    return;
                }

                chatPanel?.AppendMessage("System", $"Teaching WS failed: {error.Message}");
                statusNote = $"WS send error: {ShortError(error.Message)}";
                Debug.LogException(error, this);
                FinishWsRunBusyState();
            }
        }

        private void OnModeChanged(int index)
        {
            activeMode = index switch
            {
                1 => ChatMode.TeachingWebSocket,
                2 => ChatMode.LegacyUnityChat,
                _ => ChatMode.TeachingHttp,
            };
            statusNote = $"Switched mode to {ModeLabels[(int)activeMode]}.";
            RefreshUiState();
        }

        private void OnLessonChanged(int index)
        {
            if (index < 0 || index >= lessonOptions.Count)
            {
                return;
            }

            selectedLesson = lessonOptions[index];
            // Backend rejects changing lessons on an already-bound Session (HTTP 409),
            // so clear the cached session ID to allocate a fresh Native Session on Bind/Send.
            avatarBridge.SetLessonSelection(
                selectedLesson.CourseId,
                selectedLesson.LessonId,
                clearSession: true
            );
            boundLessonLabel = "unbound";
            statusNote = $"Selected {selectedLesson.DisplayLabel}. Click Bind or send.";
            RefreshUiState();
        }

        private async void OnBindClicked()
        {
            if (isOperationBusy || isWsRunActive)
            {
                return;
            }

            isOperationBusy = true;
            chatPanel?.SetBusy(true);
            statusNote = $"Binding {selectedLesson.DisplayLabel}...";
            RefreshUiState();

            try
            {
                TryBindSceneAvatar();
                // Always start a clean Native Session on explicit Bind to avoid 409 conflict.
                avatarBridge.SetLessonSelection(
                    selectedLesson.CourseId,
                    selectedLesson.LessonId,
                    clearSession: true
                );
                var state = await avatarBridge.EnsureSessionReadyAsync();
                if (this == null || isDestroyed || state == null)
                {
                    return;
                }

                boundLessonLabel = $"{state.course_id}/{state.lesson_id}";
                statusNote = $"Bound session {ShortId(state.session_id)} (turns={state.completed_turns}).";
            }
            catch (Exception error)
            {
                if (this == null || isDestroyed)
                {
                    return;
                }

                statusNote = $"Bind failed: {ShortError(error.Message)}";
                Debug.LogException(error, this);
            }
            finally
            {
                if (this != null && !isDestroyed)
                {
                    isOperationBusy = false;
                    chatPanel?.SetBusy(false);
                    RefreshUiState();
                }
            }
        }

        private void OnPreviewClicked()
        {
            _ = PlayPreviewAsync(EmotionLabels.Happy, 0.55f, 1200, AvatarActions.Nod, "nod");
        }

        private void OnWavePreviewClicked()
        {
            _ = PlayPreviewAsync(EmotionLabels.Happy, 0.75f, 2000, AvatarActions.Wave, "wave");
        }

        private async Task PlayPreviewAsync(
            string expression,
            float intensity,
            int durationMs,
            string action,
            string label
        )
        {
            if (isOperationBusy || isWsRunActive)
            {
                return;
            }

            isOperationBusy = true;
            chatPanel?.SetBusy(true);
            statusNote = $"Requesting /avatar/preview ({label})...";
            RefreshUiState();

            try
            {
                TryBindSceneAvatar();
                var payload = await avatarBridge.PreviewAndPlayExpressionAsync(
                    expression,
                    intensity,
                    durationMs,
                    action
                );
                if (this == null || isDestroyed || payload == null)
                {
                    return;
                }

                lastPresentationSummary = FormatControlSummary(
                    payload.avatar,
                    payload.NormalizedFallbackReason,
                    droppedReason: null
                );
                statusNote = $"Preview {label} played ({ShortId(payload.command_id)}).";
            }
            catch (Exception error)
            {
                if (this == null || isDestroyed)
                {
                    return;
                }

                statusNote = $"Preview failed: {ShortError(error.Message)}";
                Debug.LogException(error, this);
            }
            finally
            {
                if (this != null && !isDestroyed)
                {
                    isOperationBusy = false;
                    chatPanel?.SetBusy(false);
                    RefreshUiState();
                }
            }
        }

        private void OnResetClicked()
        {
            TryBindSceneAvatar();
            avatarBridge?.ResetAvatarImmediate();
            lastPresentationSummary = "neutral / idle (0.00, 0ms, reset)";
            statusNote = "Avatar reset to neutral & relaxed pose.";
            RefreshUiState();
        }

        private async void OnCancelClicked()
        {
            if (!isWsRunActive || wsClient == null || !wsClient.IsConnected ||
                string.IsNullOrWhiteSpace(activeWsRunId))
            {
                return;
            }

            var targetRunId = activeWsRunId;

            statusNote = "Cancelling active WS run...";
            RefreshUiState();

            try
            {
                await wsClient.CancelRunAsync(targetRunId);
            }
            catch (Exception error)
            {
                if (this != null && !isDestroyed)
                {
                    statusNote = $"Cancel failed: {ShortError(error.Message)}";
                    Debug.LogException(error, this);
                    RefreshUiState();
                }
            }
        }

        private void HandleWsAvatarControl(AvatarControlDispatchResult dispatch)
        {
            if (this == null || isDestroyed || dispatch == null)
            {
                return;
            }

            // TeachingRunWebSocketClient already forwards accepted dispatches to TeachingAvatarBridge;
            // here we only mirror the audited control state into the status box.
            lastPresentationSummary = FormatControlSummary(
                dispatch.ResolvedControl,
                dispatch.FallbackReason,
                dispatch.ActionDroppedReason
            );
            RefreshUiState();
        }

        private void HandleWsFrameReceived(TeachingStreamFrame frame)
        {
            if (this == null || isDestroyed || frame == null || !isWsRunActive)
            {
                return;
            }

            if (frame.Type == RunStreamEventTypes.RunStarted)
            {
                if (string.IsNullOrWhiteSpace(activeWsRunId))
                {
                    activeWsRunId = frame.RunId;
                }
                else if (!string.Equals(frame.RunId, activeWsRunId, StringComparison.Ordinal))
                {
                    return;
                }

                statusNote = $"WS run active ({ShortId(frame.RunId)}).";
                RefreshUiState();
                return;
            }

            // Ignore run-scoped frames whose run_id does not match the active turn (including any
            // stale frames arriving before run_started binds activeWsRunId) so history never unlocks UI.
            if (!string.IsNullOrWhiteSpace(frame.RunId) &&
                !string.Equals(frame.RunId, activeWsRunId, StringComparison.Ordinal))
            {
                return;
            }

            if (frame.Type == RunStreamEventTypes.AssistantDelta)
            {
                chatPanel?.AppendStreamedDelta("Teacher", frame.DeltaText);
                return;
            }

            if (!RunStreamEventTypes.IsTerminal(frame.Type))
            {
                return;
            }

            if (frame.Type == RunStreamEventTypes.RunFailed)
            {
                var err = string.IsNullOrWhiteSpace(frame.ErrorType) ? "unknown" : frame.ErrorType;
                chatPanel?.AppendMessage("System", $"Teaching run failed ({err}).");
                statusNote = $"WS run failed ({err}).";
            }
            else if (frame.Type == RunStreamEventTypes.RunCancelled)
            {
                chatPanel?.AppendMessage("System", "Teaching run cancelled.");
                statusNote = "WS run cancelled.";
            }
            else
            {
                statusNote = $"WS run finished ({frame.DurationMs} ms).";
            }

            FinishWsRunBusyState();
        }

        private void HandleWsError(string code, string message)
        {
            if (this == null || isDestroyed)
            {
                return;
            }

            chatPanel?.AppendMessage("System", $"WS error [{code}]: {message}");
            statusNote = $"WS [{code}]: {ShortError(message)}";
            if (isWsRunActive)
            {
                FinishWsRunBusyState();
            }
            else
            {
                RefreshUiState();
            }
        }

        private void HandleWsConnectionStateChanged(bool connected)
        {
            if (this == null || isDestroyed)
            {
                return;
            }

            if (!connected && isWsRunActive)
            {
                // Abandon the interrupted Run cleanly so reconnecting for a fresh turn does not
                // trigger autoResumeOnReconnect for the old Run.
                wsClient?.ClearActiveRunState();
                statusNote = "WS disconnected during run.";
                FinishWsRunBusyState();
                return;
            }

            RefreshUiState();
        }

        private void FinishWsRunBusyState()
        {
            isWsRunActive = false;
            activeWsRunId = null;
            chatPanel?.SetBusy(false, focusInputWhenIdle: true);
            RefreshUiState();
        }

        private void TryBindSceneAvatar()
        {
            if (sceneAvatarLoader == null)
            {
                sceneAvatarLoader = FindFirstObjectByType<VrmAvatarLoader>();
            }

            if (sceneAvatarLoader != null)
            {
                if (expressionController == null)
                {
                    expressionController = sceneAvatarLoader.GetComponent<VrmExpressionController>();
                    if (expressionController == null)
                    {
                        expressionController = sceneAvatarLoader.gameObject.AddComponent<VrmExpressionController>();
                    }
                }

                if (actionController == null)
                {
                    actionController = sceneAvatarLoader.GetComponent<VrmActionController>();
                    if (actionController == null)
                    {
                        actionController = sceneAvatarLoader.gameObject.AddComponent<VrmActionController>();
                    }
                }

                if (sceneAvatarLoader.Instance != null)
                {
                    expressionController.Bind(sceneAvatarLoader.Instance);
                    actionController.Bind(sceneAvatarLoader.Instance);
                }
            }

            avatarBridge?.BindDependencies(apiClient, expressionController, actionController);
        }

        private void PopulateModeDropdown()
        {
            modeDropdown.ClearOptions();
            modeDropdown.AddOptions(new List<string>(ModeLabels));
            modeDropdown.SetValueWithoutNotify((int)activeMode);
        }

        private void PopulateLessons(CourseReadDto[] courses)
        {
            lessonOptions.Clear();
            if (courses != null)
            {
                for (var i = 0; i < courses.Length; i++)
                {
                    var course = courses[i];
                    if (course == null || string.IsNullOrWhiteSpace(course.id) || course.lesson_ids == null)
                    {
                        continue;
                    }

                    for (var j = 0; j < course.lesson_ids.Length; j++)
                    {
                        var lesson = course.lesson_ids[j];
                        if (!string.IsNullOrWhiteSpace(lesson))
                        {
                            lessonOptions.Add(new LessonOption(course.id.Trim(), lesson.Trim()));
                        }
                    }
                }
            }

            if (lessonOptions.Count == 0)
            {
                lessonOptions.Add(new LessonOption(DefaultCourseId, DefaultLessonId));
            }

            var labels = new List<string>(lessonOptions.Count);
            for (var i = 0; i < lessonOptions.Count; i++)
            {
                labels.Add(lessonOptions[i].DisplayLabel);
            }

            lessonDropdown.ClearOptions();
            lessonDropdown.AddOptions(labels);

            var currentIndex = lessonOptions.FindIndex(item =>
                string.Equals(item.CourseId, selectedLesson.CourseId, StringComparison.Ordinal) &&
                string.Equals(item.LessonId, selectedLesson.LessonId, StringComparison.Ordinal)
            );
            var resolvedIndex = currentIndex >= 0 ? currentIndex : 0;
            selectedLesson = lessonOptions[resolvedIndex];
            lessonDropdown.SetValueWithoutNotify(resolvedIndex);
        }

        private void RefreshUiState()
        {
            var canEditControls = !isOperationBusy && !isWsRunActive;
            if (modeDropdown != null)
            {
                modeDropdown.interactable = canEditControls;
            }

            if (lessonDropdown != null)
            {
                lessonDropdown.interactable = canEditControls && lessonOptions.Count > 0;
            }

            if (bindButton != null)
            {
                bindButton.interactable = canEditControls;
            }

            if (previewButton != null)
            {
                previewButton.interactable = canEditControls;
            }

            if (waveButton != null)
            {
                waveButton.interactable = canEditControls;
            }

            if (resetButton != null)
            {
                resetButton.interactable = true;
            }

            if (cancelButton != null)
            {
                cancelButton.interactable = isWsRunActive &&
                    wsClient != null &&
                    wsClient.IsConnected &&
                    !string.IsNullOrWhiteSpace(activeWsRunId);
            }

            if (statusText == null)
            {
                return;
            }

            var wsState = wsClient != null && wsClient.IsConnected ? "open" : "closed";
            var vrmState = sceneAvatarLoader != null && sceneAvatarLoader.Instance != null
                ? "ready"
                : (sceneAvatarLoader != null ? "loading" : "none");
            var sessionShort = avatarBridge != null && !string.IsNullOrWhiteSpace(avatarBridge.ActiveSessionId)
                ? ShortId(avatarBridge.ActiveSessionId)
                : "none";

            statusText.SetText(
                $"Mode: {ModeLabels[(int)activeMode]} | WS: {wsState} | VRM: {vrmState}\n" +
                $"Bound: {boundLessonLabel} | Sess: {sessionShort}\n" +
                $"Avatar: {lastPresentationSummary}\n" +
                $"{statusNote}"
            );
        }

        private bool HasCompleteUiReferences()
        {
            return modeDropdown != null &&
                lessonDropdown != null &&
                bindButton != null &&
                previewButton != null &&
                resetButton != null &&
                cancelButton != null &&
                statusText != null;
        }

        private void EnsureRuntimeComponents()
        {
            if (chatPanel == null)
            {
                chatPanel = GetComponent<ChatPanelController>();
            }

            // Attach TeachingApiClient and TeachingAvatarBridge BEFORE TeachingRunWebSocketClient
            // so TeachingRunWebSocketClient.Awake() discovers TeachingAvatarBridge automatically.
            if (apiClient == null)
            {
                apiClient = GetOrAddComponent<TeachingApiClient>();
            }

            if (avatarBridge == null)
            {
                avatarBridge = GetOrAddComponent<TeachingAvatarBridge>();
            }

            if (wsClient == null)
            {
                wsClient = GetOrAddComponent<TeachingRunWebSocketClient>();
                wsClient.ClientId = apiClient.ClientId;
            }

            // Explicitly bind TeachingAvatarBridge regardless of Inspector component ordering.
            wsClient.BindAvatarBridge(avatarBridge);

            // Keep LLM Settings panel aligned with TeachingApiClient's X-Client-ID scope so
            // provider/API-key updates take effect for teaching turns in the same workspace.
            var llmConfigClient = GetComponent<LlmConfigClient>();
            if (llmConfigClient == null)
            {
                llmConfigClient = FindFirstObjectByType<LlmConfigClient>();
            }

            if (llmConfigClient != null)
            {
                llmConfigClient.SetClientId(apiClient.ClientId);
            }

            TryBindSceneAvatar();
        }

        private void InitializeUiIfBound()
        {
            if (isUiBound || !HasCompleteUiReferences())
            {
                return;
            }

            isUiBound = true;
            PopulateModeDropdown();
            PopulateLessons(null);
            avatarBridge?.SetLessonSelection(
                selectedLesson.CourseId,
                selectedLesson.LessonId,
                clearSession: false
            );
            RefreshUiState();
        }

        private void RegisterListeners()
        {
            if (listenersRegistered || !HasCompleteUiReferences())
            {
                return;
            }

            listenersRegistered = true;
            modeDropdown.onValueChanged.AddListener(OnModeChanged);
            lessonDropdown.onValueChanged.AddListener(OnLessonChanged);
            bindButton.onClick.AddListener(OnBindClicked);
            previewButton.onClick.AddListener(OnPreviewClicked);
            waveButton?.onClick.AddListener(OnWavePreviewClicked);
            resetButton.onClick.AddListener(OnResetClicked);
            cancelButton.onClick.AddListener(OnCancelClicked);

            if (chatPanel != null)
            {
                chatPanel.ExternalMessageHandler = HandleExternalChatMessage;
            }

            if (wsClient != null)
            {
                wsClient.OnAvatarControlDispatched += HandleWsAvatarControl;
                wsClient.OnFrameReceived += HandleWsFrameReceived;
                wsClient.OnErrorReceived += HandleWsError;
                wsClient.OnConnectionStateChanged += HandleWsConnectionStateChanged;
            }
        }

        private void UnregisterListeners()
        {
            if (!listenersRegistered)
            {
                return;
            }

            listenersRegistered = false;
            modeDropdown?.onValueChanged.RemoveListener(OnModeChanged);
            lessonDropdown?.onValueChanged.RemoveListener(OnLessonChanged);
            bindButton?.onClick.RemoveListener(OnBindClicked);
            previewButton?.onClick.RemoveListener(OnPreviewClicked);
            waveButton?.onClick.RemoveListener(OnWavePreviewClicked);
            resetButton?.onClick.RemoveListener(OnResetClicked);
            cancelButton?.onClick.RemoveListener(OnCancelClicked);

            if (chatPanel != null && chatPanel.ExternalMessageHandler == HandleExternalChatMessage)
            {
                chatPanel.ExternalMessageHandler = null;
            }

            if (wsClient != null)
            {
                wsClient.OnAvatarControlDispatched -= HandleWsAvatarControl;
                wsClient.OnFrameReceived -= HandleWsFrameReceived;
                wsClient.OnErrorReceived -= HandleWsError;
                wsClient.OnConnectionStateChanged -= HandleWsConnectionStateChanged;
            }
        }

        private T GetOrAddComponent<T>() where T : Component
        {
            var component = GetComponent<T>();
            return component != null ? component : gameObject.AddComponent<T>();
        }

        private static string FormatControlSummary(
            AvatarControlDto control,
            string fallbackReason,
            string droppedReason
        )
        {
            if (control == null)
            {
                return "none";
            }

            var fb = string.IsNullOrWhiteSpace(fallbackReason) ? "none" : fallbackReason;
            var dropped = string.IsNullOrWhiteSpace(droppedReason) ? string.Empty : $", {droppedReason}";
            return $"{control.expression}/{control.action} ({control.intensity:0.00}, {control.duration_ms}ms, fb={fb}{dropped})";
        }

        private static string ShortId(string id)
        {
            if (string.IsNullOrWhiteSpace(id))
            {
                return "none";
            }

            var trimmed = id.Trim();
            return trimmed.Length <= 10 ? trimmed : trimmed.Substring(0, 10);
        }

        private static string ShortError(string message)
        {
            if (string.IsNullOrWhiteSpace(message))
            {
                return "unknown";
            }

            var singleLine = message.Replace('\r', ' ').Replace('\n', ' ').Trim();
            return singleLine.Length <= 56 ? singleLine : singleLine.Substring(0, 56) + "...";
        }
    }
}
