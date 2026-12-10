using System;
using System.Collections.Generic;
using System.Globalization;

namespace ResearchAvatarAgent.Api
{
    public sealed class AvatarControlDispatchResult
    {
        public bool Accepted { get; }
        public bool IsDuplicate { get; }
        public bool IsExpired { get; }
        public bool ShouldApplyExpression { get; }
        public bool ShouldApplyAction { get; }
        public string CommandId { get; }
        public string ActionDroppedReason { get; }
        public string FallbackReason { get; }
        public AvatarControlDto ResolvedControl { get; }

        public AvatarControlDispatchResult(
            bool accepted,
            bool isDuplicate,
            bool isExpired,
            bool shouldApplyExpression,
            bool shouldApplyAction,
            string commandId,
            string actionDroppedReason,
            string fallbackReason,
            AvatarControlDto resolvedControl
        )
        {
            Accepted = accepted;
            IsDuplicate = isDuplicate;
            IsExpired = isExpired;
            ShouldApplyExpression = shouldApplyExpression;
            ShouldApplyAction = shouldApplyAction;
            CommandId = commandId ?? string.Empty;
            ActionDroppedReason = actionDroppedReason;
            FallbackReason = fallbackReason;
            ResolvedControl = resolvedControl;
        }
    }

    /// <summary>
    /// Pure C# consumer for durable `avatar_control` events (live and replayed).
    /// Enforces per-command_id deduplication and `expired_action_policy = "drop"`:
    /// - Replayed expired events still restore `expression` state, while one-shot `action` is
    ///   dropped to `idle`.
    /// - Duplicate `command_id` deliveries never replay one-shot actions or overwrite state.
    /// </summary>
    public sealed class AvatarControlEventConsumer
    {
        private readonly int maxTrackedCommands;
        private readonly HashSet<string> consumedCommandIds = new HashSet<string>(StringComparer.Ordinal);
        private readonly Queue<string> insertionOrder = new Queue<string>();

        public AvatarControlEventConsumer(int maxTrackedCommandIds = 512)
        {
            maxTrackedCommands = Math.Max(16, maxTrackedCommandIds);
        }

        public int TrackedCount => consumedCommandIds.Count;

        public void Clear()
        {
            consumedCommandIds.Clear();
            insertionOrder.Clear();
        }

        public AvatarControlDispatchResult Consume(
            AvatarControlPayloadDto payload,
            DateTimeOffset? nowUtc = null
        )
        {
            if (payload == null ||
                payload.schema_version != 1 ||
                string.IsNullOrWhiteSpace(payload.command_id) ||
                payload.avatar == null)
            {
                return new AvatarControlDispatchResult(
                    accepted: false,
                    isDuplicate: false,
                    isExpired: false,
                    shouldApplyExpression: false,
                    shouldApplyAction: false,
                    commandId: payload?.command_id,
                    actionDroppedReason: "invalid_payload",
                    fallbackReason: payload?.NormalizedFallbackReason,
                    resolvedControl: null
                );
            }

            var commandId = payload.command_id.Trim();
            var fallbackReason = payload.NormalizedFallbackReason;
            var isDuplicate = consumedCommandIds.Contains(commandId);
            var effectiveNow = nowUtc ?? DateTimeOffset.UtcNow;

            var hasValidExpiry = TryParseUtcTimestamp(payload.expires_at, out var expiresAtUtc);
            // Fail-safe: unparseable expires_at drops the one-shot action rather than replaying stale motion.
            // Backend schema fixes expired_action_policy = "drop"; any unknown/empty value still fails closed to drop.
            var isExpired = !hasValidExpiry || effectiveNow > expiresAtUtc;
            var dropPolicyActive = true;

            var clampedIntensity = (float.IsNaN(payload.avatar.intensity) || float.IsInfinity(payload.avatar.intensity))
                ? 0f
                : Math.Clamp(payload.avatar.intensity, 0f, 1f);
            var clampedDurationMs = Math.Clamp(payload.avatar.duration_ms, 0, 60000);

            if (isDuplicate)
            {
                var duplicateControl = new AvatarControlDto(
                    payload.avatar.expression,
                    AvatarActions.Idle,
                    clampedIntensity,
                    clampedDurationMs
                );
                return new AvatarControlDispatchResult(
                    accepted: true,
                    isDuplicate: true,
                    isExpired: isExpired,
                    shouldApplyExpression: false,
                    shouldApplyAction: false,
                    commandId: commandId,
                    actionDroppedReason: "duplicate_command_id",
                    fallbackReason: fallbackReason,
                    resolvedControl: duplicateControl
                );
            }

            TrackCommandId(commandId);

            var dropAction = isExpired && dropPolicyActive;
            var resolvedAction = dropAction ? AvatarActions.Idle : payload.avatar.action;
            var resolvedControl = new AvatarControlDto(
                payload.avatar.expression,
                resolvedAction,
                clampedIntensity,
                clampedDurationMs
            );

            return new AvatarControlDispatchResult(
                accepted: true,
                isDuplicate: false,
                isExpired: isExpired,
                shouldApplyExpression: true,
                shouldApplyAction: !dropAction,
                commandId: commandId,
                actionDroppedReason: dropAction ? "expired" : null,
                fallbackReason: fallbackReason,
                resolvedControl: resolvedControl
            );
        }

        private void TrackCommandId(string commandId)
        {
            if (!consumedCommandIds.Add(commandId))
            {
                return;
            }

            insertionOrder.Enqueue(commandId);
            while (insertionOrder.Count > maxTrackedCommands)
            {
                var evicted = insertionOrder.Dequeue();
                consumedCommandIds.Remove(evicted);
            }
        }

        public static bool TryParseUtcTimestamp(string value, out DateTimeOffset timestampUtc)
        {
            if (string.IsNullOrWhiteSpace(value))
            {
                timestampUtc = default;
                return false;
            }

            return DateTimeOffset.TryParse(
                value.Trim(),
                CultureInfo.InvariantCulture,
                DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal,
                out timestampUtc
            );
        }
    }
}
