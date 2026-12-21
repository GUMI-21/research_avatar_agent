using System;
using System.Threading.Tasks;
using ResearchAvatarAgent.Api;
using UnityEngine;

namespace ResearchAvatarAgent.Avatar
{
    /// <summary>
    /// Minimal live-integration bridge connecting TeachingApiClient and VrmExpressionController.
    /// Does not modify or replace the legacy ChatPanelController / UnityChatClient chain.
    /// </summary>
    public sealed class TeachingAvatarBridge : MonoBehaviour
    {
        [Header("Dependencies")]
        [SerializeField]
        private TeachingApiClient teachingApiClient;

        [SerializeField]
        private VrmExpressionController expressionController;

        [SerializeField]
        [Tooltip("Optional bounded action controller (nod/idle); auto-resolved on the same object if present.")]
        private VrmActionController actionController;

        [Header("Teaching Session")]
        [SerializeField]
        [Tooltip("Existing bound Native Session ID; leave blank to bootstrap via EnsureSessionReadyAsync.")]
        private string sessionId = string.Empty;

        [SerializeField]
        [Tooltip("Course ID to bind; leave blank with lessonId to use server default gojuon-en.")]
        private string courseId = string.Empty;

        [SerializeField]
        [Tooltip("Lesson ID to bind; leave blank with courseId to use server default hiragana-vowels.")]
        private string lessonId = string.Empty;

        [SerializeField]
        [Tooltip("Expression policy condition: rule_based (default), joint_llm, or neutral.")]
        private string expressionPolicy = ExpressionPolicyModes.RuleBased;

        [SerializeField]
        private string defaultAgentName = "Kana Teacher";

        [SerializeField]
        private string defaultAgentPrompt = "Teach Japanese kana clearly in English.";

        [Header("Inspector Quick-Test")]
        [SerializeField]
        private string testMessage = "Hello! I am ready to start learning hiragana vowels.";

        [SerializeField]
        private string previewExpression = EmotionLabels.Happy;

        [SerializeField]
        private string previewAction = AvatarActions.Nod;

        [SerializeField, Range(0f, 1f)]
        private float previewIntensity = 0.5f;

        [SerializeField, Range(0, 60000)]
        private int previewDurationMs = 1500;

        public string ActiveSessionId => sessionId;
        public string SelectedCourseId => courseId;
        public string SelectedLessonId => lessonId;
        public string SelectedExpressionPolicy =>
            ExpressionPolicyModes.Normalize(expressionPolicy, ExpressionPolicyModes.RuleBased);
        public TeachingSessionResponse LastTeachingSession { get; private set; }
        public string LastPolicyReason { get; private set; }
        public TeachingChatResponse LastChatResponse { get; private set; }
        public AvatarControlPayloadDto LastPreviewPayload { get; private set; }

        public event Action<TeachingChatResponse> OnTeachingReplyReceived;
        public event Action<AvatarControlPayloadDto> OnAvatarPreviewReceived;

        /// <summary>
        /// Allows zero-config UI controllers (e.g. TeachingPanelController) to wire scene
        /// dependencies at runtime without manual Inspector drag-and-drop.
        /// </summary>
        public void BindDependencies(
            TeachingApiClient apiClient,
            VrmExpressionController expression,
            VrmActionController action = null
        )
        {
            if (apiClient != null)
            {
                teachingApiClient = apiClient;
            }

            expressionController = expression;
            actionController = action;
        }

        /// <summary>
        /// Updates the target course/lesson selection. Clears the bound session ID by default
        /// because the backend rejects switching lessons on an already-bound Session (HTTP 409).
        /// </summary>
        public void SetLessonSelection(
            string targetCourseId,
            string targetLessonId,
            bool clearSession = true
        )
        {
            courseId = string.IsNullOrWhiteSpace(targetCourseId) ? string.Empty : targetCourseId.Trim();
            lessonId = string.IsNullOrWhiteSpace(targetLessonId) ? string.Empty : targetLessonId.Trim();
            if (clearSession)
            {
                sessionId = string.Empty;
                LastTeachingSession = null;
                LastPolicyReason = null;
            }
        }

        /// <summary>
        /// Updates the expression policy condition (rule_based / joint_llm / neutral).
        /// Clears the cached session ID by default because the backend forbids switching
        /// expression_policy on an already-bound Session (HTTP 409).
        /// </summary>
        public void SetExpressionPolicy(string policy, bool clearSession = true)
        {
            expressionPolicy = ExpressionPolicyModes.Normalize(policy, ExpressionPolicyModes.RuleBased);
            if (clearSession)
            {
                sessionId = string.Empty;
                LastTeachingSession = null;
                LastPolicyReason = null;
            }
        }

        /// <summary>
        /// Immediately resets expression weights to neutral and head nod pose to rest.
        /// </summary>
        public void ResetAvatarImmediate()
        {
            if (expressionController != null)
            {
                expressionController.ResetToNeutralImmediate();
            }

            if (actionController != null)
            {
                actionController.ResetToInitialPoseImmediate();
            }
        }

        private void Awake()
        {
            if (teachingApiClient == null)
            {
                teachingApiClient = GetComponent<TeachingApiClient>();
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

        /// <summary>
        /// Applies a validated avatar control to both expression and bounded action controllers.
        /// </summary>
        public void ApplyAvatarControl(AvatarControlDto control)
        {
            if (expressionController != null)
            {
                expressionController.ApplyControl(control);
            }

            if (actionController != null)
            {
                actionController.ApplyControl(control);
            }
        }

        /// <summary>
        /// Applies a WebSocket avatar_control dispatch result while honoring deduplication and
        /// expired_action_policy = "drop" (replayed expired events restore expression only).
        /// </summary>
        public void ApplyAvatarControlDispatch(AvatarControlDispatchResult dispatch)
        {
            if (dispatch == null || !dispatch.Accepted || dispatch.ResolvedControl == null)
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

        /// <summary>
        /// Ensures an owned Native Session exists and is bound to the selected (or default) course.
        /// Uses EnsureNativeAgentAsync so repeated Editor Play runs reuse the Native Agent without 409.
        /// </summary>
        public async Task<TeachingSessionResponse> EnsureSessionReadyAsync()
        {
            EnsureDependencies();

            await teachingApiClient.EnsureWorkspaceAsync();
            if (this == null)
            {
                return null;
            }

            if (string.IsNullOrWhiteSpace(sessionId))
            {
                var agent = await teachingApiClient.EnsureNativeAgentAsync(
                    defaultAgentName,
                    defaultAgentPrompt
                );
                if (this == null)
                {
                    return null;
                }

                var session = await teachingApiClient.CreateSessionAsync(agent.id, "Unity Teaching");
                if (this == null)
                {
                    return null;
                }

                sessionId = session.id;
            }

            // Always forward the selected expression policy; TeachingApiClient safely omits
            // blank course/lesson IDs so server defaults apply when not explicitly chosen.
            var selection = new CourseSelectionRequest(
                courseId,
                lessonId,
                expressionPolicy: SelectedExpressionPolicy
            );

            var bound = await teachingApiClient.BindTeachingAsync(sessionId, selection);
            if (this == null)
            {
                return null;
            }

            LastTeachingSession = bound;
            return bound;
        }

        /// <summary>
        /// Refreshes the latest server-maintained lesson progress (stage, item index, error streak,
        /// completion) for the active Session. Guards against teardown and mid-flight session swaps.
        /// </summary>
        public async Task<TeachingSessionResponse> RefreshTeachingStateAsync()
        {
            if (teachingApiClient == null || string.IsNullOrWhiteSpace(sessionId))
            {
                return null;
            }

            var targetSessionId = sessionId;
            var latest = await teachingApiClient.GetTeachingAsync(targetSessionId);
            if (this == null || !string.Equals(sessionId, targetSessionId, StringComparison.Ordinal))
            {
                return null;
            }

            LastTeachingSession = latest;
            return latest;
        }

        /// <summary>
        /// Sends a learner message through POST /api/v1/avatar/chat and drives the VRM expression.
        /// </summary>
        public async Task<TeachingChatResponse> SendTeachingTurnAsync(string message)
        {
            EnsureDependencies();

            if (string.IsNullOrWhiteSpace(sessionId))
            {
                var bound = await EnsureSessionReadyAsync();
                if (this == null || bound == null)
                {
                    return null;
                }
            }

            var response = await teachingApiClient.SendTeachingMessageAsync(sessionId, message);
            if (this == null)
            {
                return null;
            }

            LastChatResponse = response;
            LastPolicyReason = response.NormalizedPolicyReason;
            ApplyAvatarControl(response.avatar);

            OnTeachingReplyReceived?.Invoke(response);
            return response;
        }

        /// <summary>
        /// Calls the side-effect-free POST /api/v1/avatar/preview endpoint and plays the validated expression.
        /// </summary>
        public async Task<AvatarControlPayloadDto> PreviewAndPlayExpressionAsync(
            string expression,
            float intensity,
            int durationMs,
            string action = AvatarActions.Idle
        )
        {
            EnsureDependencies();

            var candidate = new AvatarControlDto(expression, action, intensity, durationMs);
            var payload = await teachingApiClient.PreviewAvatarAsync(candidate);
            if (this == null)
            {
                return null;
            }

            LastPreviewPayload = payload;
            ApplyAvatarControl(payload.avatar);

            OnAvatarPreviewReceived?.Invoke(payload);
            return payload;
        }

        [ContextMenu("Bootstrap & Bind Teaching Session")]
        private async void ContextBootstrapSession()
        {
            try
            {
                var state = await EnsureSessionReadyAsync();
                if (this == null || state == null)
                {
                    return;
                }

                Debug.Log(
                    $"Teaching session ready: session={state.session_id} course={state.course_id}/{state.lesson_id} turns={state.completed_turns}",
                    this
                );
            }
            catch (Exception error)
            {
                if (this != null)
                {
                    Debug.LogException(error, this);
                }
            }
        }

        [ContextMenu("Send Inspector Test Teaching Turn")]
        private async void ContextSendTestTurn()
        {
            try
            {
                var response = await SendTeachingTurnAsync(testMessage);
                if (this == null || response == null)
                {
                    return;
                }

                Debug.Log(
                    $"Teaching reply [{response.run_id}] expr={response.avatar.expression} ({response.avatar.intensity:0.00}, {response.avatar.duration_ms}ms) fallback={response.NormalizedFallbackReason ?? "none"}: {response.reply}",
                    this
                );
            }
            catch (Exception error)
            {
                if (this != null)
                {
                    Debug.LogException(error, this);
                }
            }
        }

        [ContextMenu("Preview & Play Inspector Expression")]
        private async void ContextPreviewExpression()
        {
            try
            {
                var payload = await PreviewAndPlayExpressionAsync(
                    previewExpression,
                    previewIntensity,
                    previewDurationMs,
                    previewAction
                );
                if (this == null || payload == null)
                {
                    return;
                }

                Debug.Log(
                    $"Preview played [{payload.command_id}] expr={payload.avatar.expression} ({payload.avatar.intensity:0.00}, {payload.avatar.duration_ms}ms) fallback={payload.NormalizedFallbackReason ?? "none"}",
                    this
                );
            }
            catch (Exception error)
            {
                if (this != null)
                {
                    Debug.LogException(error, this);
                }
            }
        }

        private void EnsureDependencies()
        {
            if (teachingApiClient == null)
            {
                throw new InvalidOperationException("TeachingApiClient reference is not assigned.");
            }
        }
    }
}
