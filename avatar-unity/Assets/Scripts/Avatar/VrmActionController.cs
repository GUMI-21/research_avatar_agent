using System;
using ResearchAvatarAgent.Api;
using UniVRM10;
using UnityEngine;

namespace ResearchAvatarAgent.Avatar
{
    /// <summary>
    /// Bounded head-nod controller for VRM 1.0 avatars loaded with ControlRigGenerationOption.None.
    ///
    /// Coordinate & UniVRM update-order assumptions:
    /// - Unity uses a left-handed coordinate system; standard VRM 1.0 Humanoid head bones face +Z
    ///   with +Y up and +X right. Positive rotation around local +X pitches the chin downward (nod).
    /// - Vrm10Instance uses [DefaultExecutionOrder(11000)] and runs Runtime.Process() (LookAt,
    ///   Expression, SpringBone) in LateUpdate(). This component runs in default LateUpdate()
    ///   (execution order 0), after Animator evaluation and before Vrm10Instance.LateUpdate(),
    ///   so head motion is seen by LookAt and SpringBone in the same frame.
    /// - Every frame writes `initialHeadLocalRotation * Quaternion.Euler(...)` (never incremental
    ///   accumulation), preventing pose drift or motion stacking when new commands arrive.
    /// - Never accesses Vrm10Instance.Runtime (uses Vrm10Instance.TryGetBoneTransform -> Humanoid
    ///   directly), avoiding UniVRM 0.131.0 lazy MakeRuntime() side effects during teardown.
    /// </summary>
    public sealed class VrmActionController : MonoBehaviour
    {
        private const int MaxDurationMs = 60000;

        private enum ActionPhase
        {
            Idle,
            Nodding,
            ReturningToIdle,
        }

        [SerializeField]
        [Tooltip("Optional VrmAvatarLoader providing the runtime-loaded Vrm10Instance.")]
        private VrmAvatarLoader avatarLoader;

        [SerializeField]
        [Tooltip("Optional direct Vrm10Instance reference when not using VrmAvatarLoader.")]
        private Vrm10Instance vrmInstance;

        [SerializeField, Range(0f, 15f)]
        [Tooltip("Upper bound for gentle nod pitch angle in degrees.")]
        private float maxNodAngleDegrees = 12f;

        [SerializeField]
        [Tooltip("+1 pitches chin down on standard VRM +X right head bones; set -1 if a custom rig is inverted.")]
        private float nodPitchSign = 1f;

        [SerializeField, Min(0.1f)]
        private float minNodDurationSeconds = 0.25f;

        [SerializeField, Min(0.2f)]
        private float maxNodDurationSeconds = 1.4f;

        [SerializeField, Min(0.05f)]
        private float idleReturnSeconds = 0.25f;

        private Vrm10Instance boundInstance;
        private Transform boundHeadBone;
        private Quaternion initialHeadLocalRotation = Quaternion.identity;
        private bool hasInitialHeadRotation;
        private bool waveFallbackLogged;

        private ActionPhase phase = ActionPhase.Idle;
        private float phaseElapsedSeconds;
        private float phaseDurationSeconds;
        private float startPitchDegrees;
        private float peakPitchDegrees;
        private float currentPitchDegrees;
        private string activeAction = AvatarActions.Idle;
        private bool hasPendingPoseWrite;

        public string ActiveAction => activeAction;
        public bool IsPlayingAction => phase != ActionPhase.Idle;
        public float CurrentPitchDegrees => currentPitchDegrees;

        private void Awake()
        {
            if (avatarLoader == null)
            {
                avatarLoader = GetComponent<VrmAvatarLoader>();
            }
        }

        public void Bind(Vrm10Instance instance)
        {
            if (vrmInstance != instance)
            {
                ResetState();
                RestoreCachedHeadPoseIfLoaded();
                vrmInstance = instance;
                ClearCachedBone();
            }

            EnsureHeadBoneBound();
        }

        public void ApplyControl(AvatarControlDto control)
        {
            if (control == null)
            {
                ApplyAction(AvatarActions.Idle, 0f, 0);
                return;
            }

            ApplyAction(control.action, control.intensity, control.duration_ms);
        }

        public void ApplyControl(AvatarCommand control)
        {
            if (control == null)
            {
                ApplyAction(AvatarActions.Idle, 0f, 0);
                return;
            }

            ApplyAction(control.action, control.intensity, control.duration_ms);
        }

        /// <summary>
        /// Drives bounded semantic avatar action:
        /// - idle: smoothly returns head pitch to initial local rotation.
        /// - nod: performs one bounded downward-and-return nod from current live pitch without stacking.
        /// - wave (or unknown): safely falls back to idle with a single warning log (no arm twisting).
        /// </summary>
        public void ApplyAction(string actionLabel, float intensity, int durationMs)
        {
            var normalizedAction = string.IsNullOrWhiteSpace(actionLabel)
                ? AvatarActions.Idle
                : actionLabel.Trim().ToLowerInvariant();

            if (normalizedAction == AvatarActions.Wave)
            {
                if (!waveFallbackLogged)
                {
                    waveFallbackLogged = true;
                    Debug.LogWarning(
                        "VrmActionController: action 'wave' is not enabled in this phase; falling back safely to 'idle'.",
                        this
                    );
                }

                normalizedAction = AvatarActions.Idle;
            }
            else if (normalizedAction != AvatarActions.Nod && normalizedAction != AvatarActions.Idle)
            {
                normalizedAction = AvatarActions.Idle;
            }

            var clampedIntensity = (float.IsNaN(intensity) || float.IsInfinity(intensity))
                ? 0f
                : Mathf.Clamp01(intensity);
            var clampedDurationMs = Mathf.Clamp(durationMs, 0, MaxDurationMs);

            EnsureHeadBoneBound();

            if (normalizedAction == AvatarActions.Nod && clampedIntensity > 0f && clampedDurationMs > 0)
            {
                activeAction = AvatarActions.Nod;
                startPitchDegrees = currentPitchDegrees;
                peakPitchDegrees = Mathf.Clamp(maxNodAngleDegrees * clampedIntensity, 0f, maxNodAngleDegrees);
                phaseElapsedSeconds = 0f;
                phaseDurationSeconds = Mathf.Clamp(
                    clampedDurationMs / 1000f,
                    minNodDurationSeconds,
                    Mathf.Max(minNodDurationSeconds, maxNodDurationSeconds)
                );
                phase = ActionPhase.Nodding;
                hasPendingPoseWrite = true;
                return;
            }

            activeAction = AvatarActions.Idle;
            BeginReturnToIdle();
        }

        public void ResetToInitialPoseImmediate()
        {
            ResetState();
            RestoreCachedHeadPoseIfLoaded();
        }

        private void LateUpdate()
        {
            if (!Application.isPlaying)
            {
                return;
            }

            if (phase == ActionPhase.Idle && !hasPendingPoseWrite)
            {
                return;
            }

            if (!EnsureHeadBoneBound())
            {
                // Keep state ticking down so stale nods do not linger indefinitely while model loads.
                AdvancePhaseWithoutBone(Time.deltaTime);
                return;
            }

            AdvancePhase(Time.deltaTime);
            ApplyHeadRotation();
        }

        private void OnDisable()
        {
            CleanupForTeardown();
        }

        private void OnDestroy()
        {
            CleanupForTeardown();
        }

        private void BeginReturnToIdle()
        {
            if (Mathf.Abs(currentPitchDegrees) <= 0.001f)
            {
                currentPitchDegrees = 0f;
                startPitchDegrees = 0f;
                peakPitchDegrees = 0f;
                phase = ActionPhase.Idle;
                phaseElapsedSeconds = 0f;
                phaseDurationSeconds = 0f;
                hasPendingPoseWrite = hasInitialHeadRotation;
                return;
            }

            startPitchDegrees = currentPitchDegrees;
            peakPitchDegrees = 0f;
            phaseElapsedSeconds = 0f;
            phaseDurationSeconds = Mathf.Max(0.05f, idleReturnSeconds);
            phase = ActionPhase.ReturningToIdle;
            hasPendingPoseWrite = true;
        }

        private void AdvancePhase(float deltaTime)
        {
            if (phase == ActionPhase.Nodding)
            {
                phaseElapsedSeconds += deltaTime;
                var normalized = phaseDurationSeconds > 0f
                    ? Mathf.Clamp01(phaseElapsedSeconds / phaseDurationSeconds)
                    : 1f;

                // First half smoothly bends from current live pitch to peak; second half returns to 0.
                if (normalized <= 0.5f)
                {
                    var downT = Mathf.SmoothStep(0f, 1f, normalized * 2f);
                    currentPitchDegrees = Mathf.Lerp(startPitchDegrees, peakPitchDegrees, downT);
                }
                else
                {
                    var upT = Mathf.SmoothStep(0f, 1f, (normalized - 0.5f) * 2f);
                    currentPitchDegrees = Mathf.Lerp(peakPitchDegrees, 0f, upT);
                }

                if (normalized >= 1f)
                {
                    currentPitchDegrees = 0f;
                    activeAction = AvatarActions.Idle;
                    phase = ActionPhase.Idle;
                    phaseElapsedSeconds = 0f;
                }
            }
            else if (phase == ActionPhase.ReturningToIdle)
            {
                phaseElapsedSeconds += deltaTime;
                var normalized = phaseDurationSeconds > 0f
                    ? Mathf.Clamp01(phaseElapsedSeconds / phaseDurationSeconds)
                    : 1f;
                var eased = Mathf.SmoothStep(0f, 1f, normalized);
                currentPitchDegrees = Mathf.Lerp(startPitchDegrees, 0f, eased);

                if (normalized >= 1f)
                {
                    currentPitchDegrees = 0f;
                    phase = ActionPhase.Idle;
                    phaseElapsedSeconds = 0f;
                }
            }
        }

        private void AdvancePhaseWithoutBone(float deltaTime)
        {
            AdvancePhase(deltaTime);
            if (phase == ActionPhase.Idle)
            {
                hasPendingPoseWrite = false;
            }
        }

        private void ApplyHeadRotation()
        {
            if (!hasInitialHeadRotation || boundHeadBone == null)
            {
                return;
            }

            var pitchOffset = Quaternion.Euler(currentPitchDegrees * nodPitchSign, 0f, 0f);
            boundHeadBone.localRotation = initialHeadLocalRotation * pitchOffset;
            if (phase == ActionPhase.Idle)
            {
                hasPendingPoseWrite = false;
            }
        }

        private bool EnsureHeadBoneBound()
        {
            if (!Application.isPlaying)
            {
                return false;
            }

            var instance = ResolveInstance();
            if (instance == null || !instance.gameObject.scene.isLoaded)
            {
                return false;
            }

            if (boundInstance == instance && boundHeadBone != null && hasInitialHeadRotation)
            {
                return true;
            }

            Transform head = null;
            if (!instance.TryGetBoneTransform(HumanBodyBones.Head, out head) || head == null)
            {
                var animator = instance.GetComponent<Animator>();
                if (animator != null && animator.avatar != null &&
                    animator.avatar.isValid && animator.avatar.isHuman)
                {
                    head = animator.GetBoneTransform(HumanBodyBones.Head);
                }
            }

            if (head == null)
            {
                return false;
            }

            boundInstance = instance;
            boundHeadBone = head;
            initialHeadLocalRotation = head.localRotation;
            hasInitialHeadRotation = true;
            return true;
        }

        private Vrm10Instance ResolveInstance()
        {
            if (vrmInstance != null)
            {
                return vrmInstance;
            }

            if (avatarLoader != null && avatarLoader.Instance != null)
            {
                vrmInstance = avatarLoader.Instance;
                return vrmInstance;
            }

            vrmInstance = GetComponentInChildren<Vrm10Instance>();
            return vrmInstance;
        }

        private void ResetState()
        {
            phase = ActionPhase.Idle;
            phaseElapsedSeconds = 0f;
            phaseDurationSeconds = 0f;
            startPitchDegrees = 0f;
            peakPitchDegrees = 0f;
            currentPitchDegrees = 0f;
            activeAction = AvatarActions.Idle;
            hasPendingPoseWrite = false;
        }

        private void CleanupForTeardown()
        {
            ResetState();
            RestoreCachedHeadPoseIfLoaded();
            ClearCachedBone();
        }

        private void RestoreCachedHeadPoseIfLoaded()
        {
            if (!Application.isPlaying ||
                !hasInitialHeadRotation ||
                boundHeadBone == null ||
                !boundHeadBone.gameObject.scene.isLoaded)
            {
                return;
            }

            try
            {
                boundHeadBone.localRotation = initialHeadLocalRotation;
            }
            catch (Exception)
            {
                // Ignore teardown races if the avatar hierarchy was already destroyed.
            }
        }

        private void ClearCachedBone()
        {
            boundInstance = null;
            boundHeadBone = null;
            hasInitialHeadRotation = false;
            initialHeadLocalRotation = Quaternion.identity;
        }
    }
}
