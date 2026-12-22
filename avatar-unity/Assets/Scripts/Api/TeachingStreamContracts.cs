using System;
using UnityEngine;

namespace ResearchAvatarAgent.Api
{
    public static class RunStreamEventTypes
    {
        public const string RunStarted = "run_started";
        public const string AssistantDelta = "assistant_delta";
        public const string AvatarControl = "avatar_control";
        public const string RunFinished = "run_finished";
        public const string RunFailed = "run_failed";
        public const string RunCancelled = "run_cancelled";
        public const string ReplayComplete = "replay_complete";
        public const string Error = "error";
        public const string Pong = "pong";

        public static bool IsTerminal(string eventType)
        {
            return eventType == RunFinished ||
                   eventType == RunFailed ||
                   eventType == RunCancelled;
        }
    }

    // Outbound commands matching server/app/schemas/run_stream.py.
    // Omit optional target_agent_id on send_message so JsonUtility never emits "".
    [Serializable]
    public sealed class WsSendMessageCommand
    {
        public string type = "send_message";
        public string session_id;
        public string content;

        public WsSendMessageCommand(string sessionId, string messageContent)
        {
            type = "send_message";
            session_id = sessionId;
            content = messageContent;
        }
    }

    [Serializable]
    public sealed class WsCancelRunCommand
    {
        public string type = "cancel_run";
        public string run_id;

        public WsCancelRunCommand(string runId)
        {
            type = "cancel_run";
            run_id = runId;
        }
    }

    [Serializable]
    public sealed class WsResumeRunCommand
    {
        public string type = "resume_run";
        public string run_id;
        public int after_sequence;
        public int limit = 100;

        public WsResumeRunCommand(string runId, int afterSequence = 0, int maxLimit = 100)
        {
            type = "resume_run";
            run_id = runId;
            after_sequence = Math.Max(0, afterSequence);
            limit = Math.Clamp(maxLimit, 1, 100);
        }
    }

    [Serializable]
    public sealed class WsPingCommand
    {
        public string type = "ping";
        public string request_id;

        public WsPingCommand(string requestId)
        {
            type = "ping";
            request_id = requestId;
        }
    }

    // Two-pass JsonUtility inbound deserialization envelopes:
    // Pass 1 parses top-level frame metadata (type, run_id, sequence, error/replay fields).
    // Pass 2 dispatches on `type` to deserialize nested `payload` into a concrete [Serializable]
    // DTO, avoiding JsonUtility's inability to deserialize Dictionary or untyped object fields.
    [Serializable]
    internal sealed class WsFrameHeaderDto
    {
        public string type;
        public string run_id;
        public int sequence;
        public string code;
        public string message;
        public int last_sequence;
        public int count;
        public bool has_more;
        public string request_id;
    }

    [Serializable]
    internal sealed class WsAssistantDeltaPayloadDto
    {
        public string text;
    }

    [Serializable]
    internal sealed class WsAssistantDeltaFrameDto
    {
        public WsAssistantDeltaPayloadDto payload;
    }

    [Serializable]
    internal sealed class WsAvatarControlFrameDto
    {
        public AvatarControlPayloadDto payload;
    }

    [Serializable]
    internal sealed class WsTeachingSummaryDto
    {
        public int schema_version;
        public AvatarControlDto avatar;
        public string fallback_reason;
        public string expression_policy;
        public string policy_reason;
        public string emotion_label;
        public float emotion_confidence;
        public int emotion_latency_ms;
        public string affective_intent;
    }

    [Serializable]
    internal sealed class WsTerminalPayloadDto
    {
        public int duration_ms;
        public string error_type;
        public WsTeachingSummaryDto teaching;
    }

    [Serializable]
    internal sealed class WsTerminalFrameDto
    {
        public WsTerminalPayloadDto payload;
    }

    public sealed class TeachingStreamFrame
    {
        public string Type { get; }
        public string RunId { get; }
        public int? Sequence { get; }
        public string DeltaText { get; }
        public AvatarControlPayloadDto AvatarControl { get; }
        public string ErrorCode { get; }
        public string ErrorMessage { get; }
        public string ErrorType { get; }
        public int DurationMs { get; }
        public int LastSequence { get; }
        public int ReplayCount { get; }
        public bool HasMore { get; }
        public string RequestId { get; }
        public string ExpressionPolicy { get; }
        public string PolicyReason { get; }
        public string EmotionLabel { get; }
        public float EmotionConfidence { get; }
        public int EmotionLatencyMs { get; }
        public string AffectiveIntent { get; }

        public TeachingStreamFrame(
            string type,
            string runId = null,
            int? sequence = null,
            string deltaText = null,
            AvatarControlPayloadDto avatarControl = null,
            string errorCode = null,
            string errorMessage = null,
            string errorType = null,
            int durationMs = 0,
            int lastSequence = 0,
            int replayCount = 0,
            bool hasMore = false,
            string requestId = null,
            string expressionPolicy = null,
            string policyReason = null,
            string emotionLabel = null,
            float emotionConfidence = 0f,
            int emotionLatencyMs = 0,
            string affectiveIntent = null
        )
        {
            Type = type ?? string.Empty;
            RunId = string.IsNullOrWhiteSpace(runId) ? null : runId;
            Sequence = sequence;
            DeltaText = deltaText ?? string.Empty;
            AvatarControl = avatarControl;
            ErrorCode = errorCode ?? string.Empty;
            ErrorMessage = errorMessage ?? string.Empty;
            ErrorType = errorType ?? string.Empty;
            DurationMs = durationMs;
            LastSequence = lastSequence;
            ReplayCount = replayCount;
            HasMore = hasMore;
            RequestId = requestId ?? string.Empty;
            ExpressionPolicy = string.IsNullOrWhiteSpace(expressionPolicy) ? null : expressionPolicy;
            PolicyReason = string.IsNullOrWhiteSpace(policyReason) ? null : policyReason;
            EmotionLabel = string.IsNullOrWhiteSpace(emotionLabel) ? null : emotionLabel.Trim();
            EmotionConfidence = emotionConfidence;
            EmotionLatencyMs = emotionLatencyMs;
            AffectiveIntent = string.IsNullOrWhiteSpace(affectiveIntent) ? null : affectiveIntent.Trim();
        }
    }

    public static class TeachingStreamParser
    {
        public static bool TryParse(string rawJson, out TeachingStreamFrame frame, out string parseError)
        {
            frame = null;
            parseError = null;
            if (string.IsNullOrWhiteSpace(rawJson))
            {
                parseError = "Empty WebSocket frame.";
                return false;
            }

            WsFrameHeaderDto header;
            try
            {
                header = JsonUtility.FromJson<WsFrameHeaderDto>(rawJson);
            }
            catch (Exception error)
            {
                parseError = $"Invalid WebSocket JSON: {error.Message}";
                return false;
            }

            if (header == null || string.IsNullOrWhiteSpace(header.type))
            {
                parseError = "WebSocket frame is missing type.";
                return false;
            }

            // Durable run_events sequences are 1-based; JsonUtility reads JSON null as 0.
            int? durableSequence = header.sequence > 0 ? header.sequence : (int?)null;

            try
            {
                switch (header.type)
                {
                    case RunStreamEventTypes.Error:
                        frame = new TeachingStreamFrame(
                            header.type,
                            errorCode: header.code,
                            errorMessage: header.message
                        );
                        return true;

                    case RunStreamEventTypes.ReplayComplete:
                        frame = new TeachingStreamFrame(
                            header.type,
                            runId: header.run_id,
                            lastSequence: header.last_sequence,
                            replayCount: header.count,
                            hasMore: header.has_more
                        );
                        return true;

                    case RunStreamEventTypes.Pong:
                        frame = new TeachingStreamFrame(header.type, requestId: header.request_id);
                        return true;

                    case RunStreamEventTypes.AssistantDelta:
                        var deltaEnvelope = JsonUtility.FromJson<WsAssistantDeltaFrameDto>(rawJson);
                        frame = new TeachingStreamFrame(
                            header.type,
                            runId: header.run_id,
                            sequence: null,
                            deltaText: deltaEnvelope?.payload?.text
                        );
                        return true;

                    case RunStreamEventTypes.AvatarControl:
                        var avatarEnvelope = JsonUtility.FromJson<WsAvatarControlFrameDto>(rawJson);
                        frame = new TeachingStreamFrame(
                            header.type,
                            runId: header.run_id,
                            sequence: durableSequence,
                            avatarControl: avatarEnvelope?.payload
                        );
                        return true;

                    case RunStreamEventTypes.RunFinished:
                    case RunStreamEventTypes.RunFailed:
                    case RunStreamEventTypes.RunCancelled:
                        var terminalEnvelope = JsonUtility.FromJson<WsTerminalFrameDto>(rawJson);
                        var teachingSummary = terminalEnvelope?.payload?.teaching;
                        frame = new TeachingStreamFrame(
                            header.type,
                            runId: header.run_id,
                            sequence: durableSequence,
                            errorType: terminalEnvelope?.payload?.error_type,
                            durationMs: terminalEnvelope?.payload?.duration_ms ?? 0,
                            expressionPolicy: teachingSummary?.expression_policy,
                            policyReason: teachingSummary?.policy_reason,
                            emotionLabel: teachingSummary?.emotion_label,
                            emotionConfidence: teachingSummary?.emotion_confidence ?? 0f,
                            emotionLatencyMs: teachingSummary?.emotion_latency_ms ?? 0,
                            affectiveIntent: teachingSummary?.affective_intent
                        );
                        return true;

                    default:
                        // Forward-compatible: preserve type, run_id and durable sequence for other events.
                        frame = new TeachingStreamFrame(
                            header.type,
                            runId: header.run_id,
                            sequence: durableSequence
                        );
                        return true;
                }
            }
            catch (Exception error)
            {
                frame = null;
                parseError = $"Invalid WebSocket payload for '{header.type}': {error.Message}";
                return false;
            }
        }
    }
}
