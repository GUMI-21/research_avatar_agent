using System;

namespace ResearchAvatarAgent.Api
{
    // DTOs mirror server/app/schemas/teaching.py and server/app/schemas/avatar.py.
    // Unity JsonUtility requires [Serializable] classes with public fields and
    // deserializes JSON null strings as empty string (""), so nullable fields
    // expose helper properties that normalize whitespace/empty values.

    [Serializable]
    public sealed class AvatarControlDto
    {
        public string expression = EmotionLabels.Neutral;
        public string action = AvatarActions.Idle;
        public float intensity;
        public int duration_ms;

        public AvatarControlDto()
        {
        }

        public AvatarControlDto(
            string expressionLabel,
            string actionLabel = AvatarActions.Idle,
            float expressionIntensity = 0f,
            int durationMs = 0
        )
        {
            expression = string.IsNullOrWhiteSpace(expressionLabel)
                ? EmotionLabels.Neutral
                : expressionLabel.Trim();
            action = string.IsNullOrWhiteSpace(actionLabel)
                ? AvatarActions.Idle
                : actionLabel.Trim();
            intensity = expressionIntensity;
            duration_ms = durationMs;
        }
    }

    [Serializable]
    public sealed class AvatarControlPayloadDto
    {
        public int schema_version;
        public string command_id;
        public AvatarControlDto avatar;
        public string fallback_reason;
        public string issued_at;
        public string expires_at;
        public string expired_action_policy;

        public bool HasFallback => !string.IsNullOrWhiteSpace(fallback_reason);

        public string NormalizedFallbackReason =>
            string.IsNullOrWhiteSpace(fallback_reason) ? null : fallback_reason;
    }

    [Serializable]
    public sealed class AvatarPreviewRequestDto
    {
        public int schema_version = 1;
        public AvatarControlDto avatar;

        public AvatarPreviewRequestDto(AvatarControlDto candidate)
        {
            schema_version = 1;
            avatar = candidate ?? new AvatarControlDto();
        }
    }

    public static class ExpressionPolicyModes
    {
        public const string JointLlm = "joint_llm";
        public const string Neutral = "neutral";
        public const string RuleBased = "rule_based";
        public const string Adaptive = "adaptive";

        /// <summary>
        /// Normalizes policy identifiers to a supported backend mode so JsonUtility
        /// never serializes blank strings that would fail backend Pydantic validation.
        /// </summary>
        public static string Normalize(string policy, string fallback = JointLlm)
        {
            if (string.IsNullOrWhiteSpace(policy))
            {
                return fallback;
            }

            var normalized = policy.Trim().ToLowerInvariant();
            return normalized == JointLlm ||
                   normalized == Neutral ||
                   normalized == RuleBased ||
                   normalized == Adaptive
                ? normalized
                : fallback;
        }
    }

    [Serializable]
    public sealed class LessonTemplateDto
    {
        public string lesson_id;
        public string title;
        public string[] stages;
        public string[] items;
        public int max_hints_per_item;
        public int completion_turns_target;
    }

    [Serializable]
    public sealed class CourseSelectionRequest
    {
        public string course_id;
        public string lesson_id;
        public string instruction_language = "en";
        public string target_language = "ja";
        public string expression_policy = ExpressionPolicyModes.JointLlm;

        public CourseSelectionRequest()
        {
        }

        public CourseSelectionRequest(
            string courseId,
            string lessonId,
            string instructionLanguage = "en",
            string targetLanguage = "ja",
            string expressionPolicy = ExpressionPolicyModes.JointLlm
        )
        {
            course_id = courseId;
            lesson_id = lessonId;
            instruction_language = string.IsNullOrWhiteSpace(instructionLanguage)
                ? "en"
                : instructionLanguage.Trim();
            target_language = string.IsNullOrWhiteSpace(targetLanguage)
                ? "ja"
                : targetLanguage.Trim();
            expression_policy = ExpressionPolicyModes.Normalize(expressionPolicy);
        }
    }

    // Minimal payload used when callers select only expression_policy and let the
    // server apply its default course_id/lesson_id without emitting blank strings.
    [Serializable]
    internal sealed class PolicyOnlySelectionRequest
    {
        public string expression_policy;

        public PolicyOnlySelectionRequest(string expressionPolicy)
        {
            expression_policy = ExpressionPolicyModes.Normalize(expressionPolicy);
        }
    }

    [Serializable]
    public sealed class CourseReadDto
    {
        public string id;
        public string name;
        public string description;
        public string[] lesson_ids;
        public LessonTemplateDto[] lesson_templates;
        public string version_hash;
        public string instruction_language;
        public string target_language;
    }

    [Serializable]
    public sealed class CourseListResponse
    {
        public CourseReadDto[] courses;
    }

    [Serializable]
    public sealed class TeachingSessionResponse
    {
        public string session_id;
        public string course_id;
        public string lesson_id;
        public string instruction_language;
        public string target_language;
        public string expression_policy;
        public string course_version;
        public string current_stage;
        public int current_item_index;
        public int consecutive_errors;
        public bool lesson_completed;
        public int completed_turns;
        public int state_version;
        public string created_at;
        public string updated_at;

        public string NormalizedExpressionPolicy =>
            ExpressionPolicyModes.Normalize(expression_policy);

        public string NormalizedStage =>
            string.IsNullOrWhiteSpace(current_stage) ? "intro" : current_stage.Trim();
    }

    [Serializable]
    public sealed class TeachingChatRequest
    {
        public string session_id;
        public string message;

        public TeachingChatRequest(string sessionId, string userMessage)
        {
            session_id = sessionId;
            message = userMessage;
        }
    }

    [Serializable]
    public sealed class TeachingChatResponse
    {
        public int schema_version;
        public string session_id;
        public string run_id;
        public string reply;
        public AvatarControlDto avatar;
        public string fallback_reason;
        public string expression_policy;
        public string policy_reason;
        public string emotion_label;
        public float emotion_confidence;
        public int emotion_latency_ms;
        public string affective_intent;

        public bool HasFallback => !string.IsNullOrWhiteSpace(fallback_reason);

        public string NormalizedFallbackReason =>
            string.IsNullOrWhiteSpace(fallback_reason) ? null : fallback_reason;

        public string NormalizedPolicyReason =>
            string.IsNullOrWhiteSpace(policy_reason) ? null : policy_reason;

        public string NormalizedEmotionLabel =>
            string.IsNullOrWhiteSpace(emotion_label) ? null : emotion_label.Trim();

        public string NormalizedAffectiveIntent =>
            string.IsNullOrWhiteSpace(affective_intent) ? null : affective_intent.Trim();
    }

    [Serializable]
    public sealed class TeachingPresentationDto
    {
        public string run_id;
        public string command_id;
        public string course_id;
        public string lesson_id;
        public string course_version;
        public int schema_version;
        public AvatarControlDto avatar;
        public string fallback_reason;
        public string expression_policy;
        public string policy_reason;
        public string emotion_label;
        public float emotion_confidence;
        public int emotion_latency_ms;
        public string affective_intent;

        public string NormalizedEmotionLabel =>
            string.IsNullOrWhiteSpace(emotion_label) ? null : emotion_label.Trim();

        public string NormalizedAffectiveIntent =>
            string.IsNullOrWhiteSpace(affective_intent) ? null : affective_intent.Trim();
    }

    // Minimal workspace bootstrap contracts for creating an owned Native Session
    // without reusing the legacy hardcoded "unity-demo" session ID.
    [Serializable]
    public sealed class WorkspaceCreateRequest
    {
        public string username;

        public WorkspaceCreateRequest(string clientId)
        {
            username = clientId;
        }
    }

    [Serializable]
    public sealed class WorkspaceReadDto
    {
        public string username;
        public string created_at;
    }

    [Serializable]
    public sealed class NativeAgentCreateRequest
    {
        public string name;
        public string system_prompt;
        public string runtime = "native";

        public NativeAgentCreateRequest(string agentName, string prompt)
        {
            name = agentName;
            system_prompt = prompt;
            runtime = "native";
        }
    }

    [Serializable]
    public sealed class AgentReadDto
    {
        public string id;
        public string client_id;
        public string name;
        public string runtime;
        public string provider;
        public string model;
    }

    [Serializable]
    public sealed class AgentListResponse
    {
        public AgentReadDto[] agents;
    }

    [Serializable]
    public sealed class SessionCreateRequest
    {
        public string agent_id;
        public string title;

        public SessionCreateRequest(string agentId, string sessionTitle)
        {
            agent_id = agentId;
            title = sessionTitle;
        }
    }

    [Serializable]
    public sealed class SessionReadDto
    {
        public string id;
        public string client_id;
        public string agent_id;
        public string title;
    }

    [Serializable]
    internal sealed class ApiErrorEnvelope
    {
        public string detail;
    }
}
