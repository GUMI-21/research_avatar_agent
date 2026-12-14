using System;
using System.Text;
using ResearchAvatarAgent.Api;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace ResearchAvatarAgent.UI
{
    [RequireComponent(typeof(UnityChatClient))]
    public sealed class ChatPanelController : MonoBehaviour
    {
        [SerializeField]
        private TMP_InputField messageInput;

        [SerializeField]
        private TMP_Text historyText;

        [SerializeField]
        private Button sendButton;

        [SerializeField]
        private ScrollRect historyScroll;

        private readonly StringBuilder history = new();
        private UnityChatClient chatClient;
        private bool isSending;
        private bool hasOpenStreamBlock;

        /// <summary>
        /// Optional external message interceptor (used by TeachingPanelController in HTTP/WS modes).
        /// Returning true takes ownership of busy state and chat history; returning false (or leaving
        /// null) preserves the legacy UnityChatClient (/api/v1/unity/chat) flow unchanged.
        /// </summary>
        public Func<string, bool> ExternalMessageHandler { get; set; }

        public bool IsBusy => isSending;

        public void Bind(
            TMP_InputField input,
            TMP_Text chatHistory,
            Button button,
            ScrollRect scroll
        )
        {
            messageInput = input;
            historyText = chatHistory;
            sendButton = button;
            historyScroll = scroll;
        }

        private void Awake()
        {
            chatClient = GetComponent<UnityChatClient>();
            if (messageInput == null ||
                historyText == null ||
                sendButton == null ||
                historyScroll == null)
            {
                Debug.LogError("Chat panel UI references are incomplete.", this);
                enabled = false;
            }
        }

        private void OnEnable()
        {
            if (sendButton == null || messageInput == null)
            {
                return;
            }

            sendButton.onClick.AddListener(SendCurrentMessage);
            messageInput.onSubmit.AddListener(SubmitFromKeyboard);
        }

        private void OnDisable()
        {
            sendButton?.onClick.RemoveListener(SendCurrentMessage);
            messageInput?.onSubmit.RemoveListener(SubmitFromKeyboard);
        }

        private void SubmitFromKeyboard(string _)
        {
            SendCurrentMessage();
        }

        // Unity UI events require a void callback, so errors are handled inside.
        private async void SendCurrentMessage()
        {
            var message = messageInput.text.Trim();
            if (isSending || string.IsNullOrEmpty(message))
            {
                return;
            }

            messageInput.text = string.Empty;
            if (ExternalMessageHandler != null && ExternalMessageHandler(message))
            {
                return;
            }

            SetBusy(true);
            AppendMessage("You", message);

            try
            {
                var response = await chatClient.SendMessageAsync(message);
                if (this == null)
                {
                    return;
                }

                AppendMessage("Avatar", response.reply);
            }
            catch (Exception error)
            {
                if (this != null)
                {
                    AppendMessage("System", $"Request failed: {error.Message}");
                    Debug.LogException(error, this);
                }
            }
            finally
            {
                if (this != null)
                {
                    SetBusy(false, focusInputWhenIdle: true);
                }
            }
        }

        /// <summary>
        /// Toggles chat input/send availability for external HTTP or streaming WS turns.
        /// </summary>
        public void SetBusy(bool busy, bool focusInputWhenIdle = false)
        {
            isSending = busy;
            if (!busy)
            {
                hasOpenStreamBlock = false;
            }

            SetInputEnabled(!busy);
            if (!busy && focusInputWhenIdle && messageInput != null)
            {
                messageInput.ActivateInputField();
            }
        }

        /// <summary>
        /// Appends a complete speaker message block and scrolls the history view to the bottom.
        /// </summary>
        public void AppendMessage(string speaker, string message)
        {
            hasOpenStreamBlock = false;
            AppendHistory(speaker, message);
        }

        /// <summary>
        /// Appends a plain-text streaming delta into the active assistant reply block.
        /// Opens the speaker header automatically on the first chunk.
        /// </summary>
        public void AppendStreamedDelta(string speaker, string delta)
        {
            if (string.IsNullOrEmpty(delta) || historyText == null || historyScroll == null)
            {
                return;
            }

            if (!hasOpenStreamBlock)
            {
                if (history.Length > 0)
                {
                    history.AppendLine();
                }

                history.AppendLine($"{speaker}:");
                hasOpenStreamBlock = true;
            }

            history.Append(delta);
            RefreshHistoryView();
        }

        private void SetInputEnabled(bool value)
        {
            if (messageInput != null)
            {
                messageInput.interactable = value;
            }

            if (sendButton != null)
            {
                sendButton.interactable = value;
            }
        }

        private void AppendHistory(string speaker, string message)
        {
            if (historyText == null || historyScroll == null)
            {
                return;
            }

            if (history.Length > 0)
            {
                history.AppendLine();
            }

            history.AppendLine($"{speaker}:");
            history.Append(message);
            RefreshHistoryView();
        }

        private void RefreshHistoryView()
        {
            historyText.SetText(history.ToString());

            // Layout updates one frame late; force it before scrolling to the bottom.
            Canvas.ForceUpdateCanvases();
            historyScroll.verticalNormalizedPosition = 0f;
        }
    }
}
