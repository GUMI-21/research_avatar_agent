using System;
using ResearchAvatarAgent.Api;
using UniVRM10;
using UnityEngine;

namespace ResearchAvatarAgent.Avatar
{
    /// <summary>
    /// Upper-body pose and bounded action controller (relaxed standing pose, subtle breathing,
    /// head nod, and right-hand wave) for VRM 1.0 avatars loaded with ControlRigGenerationOption.None.
    ///
    /// Coordinate & UniVRM update-order assumptions (verified against UniVRM 0.131.0):
    /// - Vrm10Importer imports glTF VRM 1.0 using Axes.X (ReverseX) into Unity's left-handed space:
    ///   avatar forward is +Z (Vrm10RuntimeLookAt), up is +Y, character's RIGHT is +X, LEFT is -X
    ///   (UniHumanoid.BoneMapping maps LeftUpperArm -> Vector3.left and RightUpperArm -> Vector3.right).
    /// - Left-handed Unity rotation signs in normalized T-Pose space:
    ///   * +X axis (Right): +angle pitches +Y -> +Z and +Z -> -Y (chin down for nod; -angle tilts
    ///     hanging -Y arms forward toward +Z, and -80 deg externally rolls RightUpperArm so palm faces +Z).
    ///   * +Y axis (Up): +angle turns +Z -> +X and -X -> +Z (LeftLowerArm elbow bends forward with +angle;
    ///     RightLowerArm elbow bends forward with -angle).
    ///   * +Z axis (Forward): +angle moves +X -> +Y and -X -> -Y (LeftUpperArm drops down with +angle;
    ///     RightUpperArm drops down with -angle).
    /// - Every bone writes `initialLocalRotation * (Inverse(initialRootRel) * delta * initialRootRel)`
    ///   (same conjugation as Vrm10ControlBone.ProcessRecursively), so normalized deltas work even on
    ///   models with non-identity rest bone axes or rotated scene roots, with zero incremental drift.
    /// - Runs in default LateUpdate() (order 0) before Vrm10Instance.LateUpdate() (order 11000) so
    ///   LookAt and SpringBone observe the final pose in the same frame.
    /// - Never accesses Vrm10Instance.Runtime (uses TryGetBoneTransform / Animator directly), avoiding
    ///   UniVRM 0.131.0 lazy MakeRuntime() side effects during disable/destroy teardown.
    /// </summary>
    public sealed class VrmActionController : MonoBehaviour
    {
        private const int MaxDurationMs = 60000;

        private enum ActionPhase
        {
            Idle,
            Nodding,
            Waving,
            ReturningToIdle,
        }

        private struct CachedBone
        {
            public Transform Bone;
            public Quaternion InitialLocalRotation;
            public Quaternion InitialRootRelativeRotation;
            public bool IsBound;

            public bool IsValid => IsBound && Bone != null;
        }

        [Header("Avatar Source")]
        [SerializeField]
        [Tooltip("Optional VrmAvatarLoader providing the runtime-loaded Vrm10Instance.")]
        private VrmAvatarLoader avatarLoader;

        [SerializeField]
        [Tooltip("Optional direct Vrm10Instance reference when not using VrmAvatarLoader.")]
        private Vrm10Instance vrmInstance;

        [Header("Relaxed Default Standing Pose")]
        [SerializeField]
        [Tooltip("Apply a natural relaxed standing pose (arms lowered, gentle elbow bend) instead of T-Pose.")]
        private bool applyRelaxedDefaultPose = true;

        [SerializeField, Range(0f, 85f)]
        [Tooltip("Downward angle from horizontal T-Pose for both upper arms in degrees.")]
        private float armDropAngleDegrees = 72f;

        [SerializeField, Range(0f, 25f)]
        [Tooltip("Slight forward tilt of lowered upper arms so hands clear the hips naturally.")]
        private float armForwardAngleDegrees = 6f;

        [SerializeField, Range(0f, 45f)]
        [Tooltip("Natural forward elbow flexion for both forearms in the relaxed default pose.")]
        private float elbowBendDegrees = 14f;

        [Header("Idle Breathing")]
        [SerializeField]
        [Tooltip("Overlay subtle torso and shoulder breathing motion in idle and default poses.")]
        private bool enableIdleBreathing = true;

        [SerializeField, Range(1.5f, 10f)]
        [Tooltip("Full inhale-exhale breathing cycle period in seconds.")]
        private float breathingCycleSeconds = 4.2f;

        [SerializeField, Range(0f, 4f)]
        [Tooltip("Maximum torso pitch lift in degrees during inhale.")]
        private float breathingAmplitudeDegrees = 1.2f;

        [Header("Nod Action")]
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

        [Header("Wave Action")]
        [SerializeField, Range(-20f, 30f)]
        [Tooltip("Right upper arm elevation angle around +Z during wave apex (0 = horizontal).")]
        private float waveUpperArmLiftDegrees = 8f;

        [SerializeField, Range(0f, 45f)]
        [Tooltip("Right upper arm forward yaw angle toward the learner during wave apex.")]
        private float waveUpperArmForwardDegrees = 22f;

        [SerializeField, Range(45f, 100f)]
        [Tooltip("External shoulder roll around +X so the palm faces forward and the elbow bends upward.")]
        private float waveUpperArmExternalRollDegrees = 80f;

        [SerializeField, Range(50f, 110f)]
        [Tooltip("Center elbow flexion angle around Y during right-hand wave.")]
        private float waveElbowCenterDegrees = 82f;

        [SerializeField, Range(5f, 30f)]
        [Tooltip("Forearm side-to-side wave half-amplitude in degrees.")]
        private float waveForearmSwingDegrees = 18f;

        [SerializeField, Range(1f, 5f)]
        [Tooltip("Number of gentle forearm wave cycles during the hold window.")]
        private float waveCycles = 2.5f;

        [SerializeField, Min(0.4f)]
        private float minWaveDurationSeconds = 0.9f;

        [SerializeField, Min(0.8f)]
        private float maxWaveDurationSeconds = 3.0f;

        [Header("Transition")]
        [SerializeField, Min(0.05f)]
        private float idleReturnSeconds = 0.3f;

        private Vrm10Instance boundInstance;
        private bool hasCachedBones;
        private bool poseAppliedToRig;
        private bool waveFallbackLogged;

        private CachedBone headBone;
        private CachedBone spineBone;
        private CachedBone chestBone;
        private CachedBone leftShoulderBone;
        private CachedBone rightShoulderBone;
        private CachedBone leftUpperArmBone;
        private CachedBone rightUpperArmBone;
        private CachedBone leftLowerArmBone;
        private CachedBone rightLowerArmBone;

        private ActionPhase phase = ActionPhase.Idle;
        private float phaseElapsedSeconds;
        private float phaseDurationSeconds;
        private float breathingElapsedSeconds;

        private float startPitchDegrees;
        private float peakPitchDegrees;
        private float currentPitchDegrees;

        private float startWaveBlend;
        private float currentWaveBlend;
        private float startWaveOscDegrees;
        private float currentWaveOscDegrees;
        private float waveIntensityScale = 1f;

        private string activeAction = AvatarActions.Idle;
        private bool hasPendingPoseWrite;

        public string ActiveAction => activeAction;
        public bool IsPlayingAction => phase != ActionPhase.Idle;
        public float CurrentPitchDegrees => currentPitchDegrees;
        public float CurrentWaveBlend => currentWaveBlend;

        private void Awake()
        {
            if (avatarLoader == null)
            {
                avatarLoader = GetComponent<VrmAvatarLoader>();
            }
        }

        public void Bind(Vrm10Instance instance)
        {
            if (boundInstance != instance)
            {
                ResetState();
                RestoreCachedBonesToRawInitialPoseIfLoaded();
                ClearCachedBones();
            }

            vrmInstance = instance;
            if (EnsureBonesBound() && (applyRelaxedDefaultPose || enableIdleBreathing))
            {
                ApplyCurrentPose();
            }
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
        /// Drives bounded semantic avatar action on top of the relaxed standing pose:
        /// - idle: smoothly returns head and right arm to the relaxed standing pose + breathing.
        /// - nod: performs one bounded downward-and-return head nod while keeping arms relaxed.
        /// - wave: smoothly raises right arm, waves 2-3 times, and returns to relaxed standing pose
        ///   (falls back safely to idle with a single log if right-arm bones are unavailable).
        /// </summary>
        public void ApplyAction(string actionLabel, float intensity, int durationMs)
        {
            var normalizedAction = string.IsNullOrWhiteSpace(actionLabel)
                ? AvatarActions.Idle
                : actionLabel.Trim().ToLowerInvariant();

            if (normalizedAction != AvatarActions.Nod &&
                normalizedAction != AvatarActions.Wave &&
                normalizedAction != AvatarActions.Idle)
            {
                normalizedAction = AvatarActions.Idle;
            }

            var clampedIntensity = (float.IsNaN(intensity) || float.IsInfinity(intensity))
                ? 0f
                : Mathf.Clamp01(intensity);
            var clampedDurationMs = Mathf.Clamp(durationMs, 0, MaxDurationMs);

            EnsureBonesBound();

            if (normalizedAction == AvatarActions.Nod && clampedIntensity > 0f && clampedDurationMs > 0)
            {
                activeAction = AvatarActions.Nod;
                startPitchDegrees = currentPitchDegrees;
                peakPitchDegrees = Mathf.Clamp(maxNodAngleDegrees * clampedIntensity, 0f, maxNodAngleDegrees);
                startWaveBlend = currentWaveBlend;
                startWaveOscDegrees = currentWaveOscDegrees;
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

            if (normalizedAction == AvatarActions.Wave && clampedIntensity > 0f && clampedDurationMs > 0)
            {
                if (hasCachedBones && !CanPerformWave())
                {
                    LogMissingWaveBonesOnce();
                    activeAction = AvatarActions.Idle;
                    BeginReturnToIdle();
                    return;
                }

                activeAction = AvatarActions.Wave;
                startPitchDegrees = currentPitchDegrees;
                peakPitchDegrees = 0f;
                startWaveBlend = currentWaveBlend;
                startWaveOscDegrees = currentWaveOscDegrees;
                waveIntensityScale = Mathf.Lerp(0.55f, 1f, clampedIntensity);
                phaseElapsedSeconds = 0f;
                phaseDurationSeconds = Mathf.Clamp(
                    clampedDurationMs / 1000f,
                    minWaveDurationSeconds,
                    Mathf.Max(minWaveDurationSeconds, maxWaveDurationSeconds)
                );
                phase = ActionPhase.Waving;
                hasPendingPoseWrite = true;
                return;
            }

            activeAction = AvatarActions.Idle;
            BeginReturnToIdle();
        }

        /// <summary>
        /// Immediately cancels active nod/wave actions and returns to the default standing pose
        /// (relaxed standing pose when enabled, or raw T-Pose when disabled).
        /// </summary>
        public void ResetToInitialPoseImmediate()
        {
            ResetState();
            breathingElapsedSeconds = 0f;
            if (!Application.isPlaying)
            {
                return;
            }

            if (!EnsureBonesBound())
            {
                return;
            }

            if (applyRelaxedDefaultPose)
            {
                ApplyCurrentPose();
            }
            else
            {
                RestoreCachedBonesToRawInitialPoseIfLoaded();
            }
        }

        private void LateUpdate()
        {
            if (!Application.isPlaying)
            {
                return;
            }

            var needsContinuousPose = applyRelaxedDefaultPose || enableIdleBreathing;
            if (!needsContinuousPose && phase == ActionPhase.Idle && !hasPendingPoseWrite && !poseAppliedToRig)
            {
                return;
            }

            if (!EnsureBonesBound())
            {
                // Keep action timers advancing so stale commands do not linger while a VRM loads.
                AdvancePhaseWithoutBone(Time.deltaTime);
                return;
            }

            if (phase == ActionPhase.Waving && !CanPerformWave())
            {
                LogMissingWaveBonesOnce();
                activeAction = AvatarActions.Idle;
                BeginReturnToIdle();
            }

            var deltaTime = Time.deltaTime;
            if (enableIdleBreathing)
            {
                breathingElapsedSeconds += deltaTime;
            }
            else
            {
                breathingElapsedSeconds = 0f;
            }

            AdvancePhase(deltaTime);

            if (!needsContinuousPose && phase == ActionPhase.Idle &&
                Mathf.Abs(currentPitchDegrees) <= 0.001f &&
                currentWaveBlend <= 0.001f)
            {
                RestoreCachedBonesToRawInitialPoseIfLoaded();
                hasPendingPoseWrite = false;
                return;
            }

            ApplyCurrentPose();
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
            if (Mathf.Abs(currentPitchDegrees) <= 0.001f &&
                currentWaveBlend <= 0.001f &&
                Mathf.Abs(currentWaveOscDegrees) <= 0.001f)
            {
                currentPitchDegrees = 0f;
                startPitchDegrees = 0f;
                peakPitchDegrees = 0f;
                currentWaveBlend = 0f;
                startWaveBlend = 0f;
                currentWaveOscDegrees = 0f;
                startWaveOscDegrees = 0f;
                phase = ActionPhase.Idle;
                phaseElapsedSeconds = 0f;
                phaseDurationSeconds = 0f;
                hasPendingPoseWrite = hasCachedBones;
                return;
            }

            startPitchDegrees = currentPitchDegrees;
            peakPitchDegrees = 0f;
            startWaveBlend = currentWaveBlend;
            startWaveOscDegrees = currentWaveOscDegrees;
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

                // If nodding interrupted a wave, smoothly lower the right arm back to relaxed pose.
                var armDecayT = Mathf.SmoothStep(
                    0f,
                    1f,
                    Mathf.Clamp01(phaseElapsedSeconds / Mathf.Max(0.05f, idleReturnSeconds))
                );
                currentWaveBlend = Mathf.Lerp(startWaveBlend, 0f, armDecayT);
                currentWaveOscDegrees = Mathf.Lerp(startWaveOscDegrees, 0f, armDecayT);

                if (normalized >= 1f)
                {
                    currentPitchDegrees = 0f;
                    currentWaveBlend = 0f;
                    currentWaveOscDegrees = 0f;
                    activeAction = AvatarActions.Idle;
                    phase = ActionPhase.Idle;
                    phaseElapsedSeconds = 0f;
                }
            }
            else if (phase == ActionPhase.Waving)
            {
                phaseElapsedSeconds += deltaTime;
                var normalized = phaseDurationSeconds > 0f
                    ? Mathf.Clamp01(phaseElapsedSeconds / phaseDurationSeconds)
                    : 1f;

                // If waving interrupted a nod, smoothly return head pitch to 0.
                var headDecayT = Mathf.SmoothStep(
                    0f,
                    1f,
                    Mathf.Clamp01(phaseElapsedSeconds / Mathf.Max(0.05f, idleReturnSeconds))
                );
                currentPitchDegrees = Mathf.Lerp(startPitchDegrees, 0f, headDecayT);

                // Wave envelope: 0..0.25 raise arm, 0.25..0.75 gentle forearm waves, 0.75..1.0 lower arm.
                if (normalized <= 0.25f)
                {
                    var raiseT = Mathf.SmoothStep(0f, 1f, normalized / 0.25f);
                    currentWaveBlend = Mathf.Lerp(startWaveBlend, 1f, raiseT);
                    currentWaveOscDegrees = Mathf.Lerp(startWaveOscDegrees, 0f, raiseT);
                }
                else if (normalized < 0.75f)
                {
                    currentWaveBlend = 1f;
                    var oscT = (normalized - 0.25f) / 0.5f;
                    // Smoothly taper swing amplitude at the entry and exit of the waving window.
                    var edgeEnvelope = Mathf.SmoothStep(0f, 1f, Mathf.Clamp01(oscT / 0.15f)) *
                        Mathf.SmoothStep(0f, 1f, Mathf.Clamp01((1f - oscT) / 0.15f));
                    currentWaveOscDegrees = Mathf.Sin(oscT * Mathf.PI * 2f * waveCycles) *
                        waveForearmSwingDegrees *
                        waveIntensityScale *
                        edgeEnvelope;
                }
                else
                {
                    var lowerT = Mathf.SmoothStep(0f, 1f, (normalized - 0.75f) / 0.25f);
                    currentWaveBlend = Mathf.Lerp(1f, 0f, lowerT);
                    currentWaveOscDegrees = 0f;
                }

                if (normalized >= 1f)
                {
                    currentPitchDegrees = 0f;
                    currentWaveBlend = 0f;
                    currentWaveOscDegrees = 0f;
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
                currentWaveBlend = Mathf.Lerp(startWaveBlend, 0f, eased);
                currentWaveOscDegrees = Mathf.Lerp(startWaveOscDegrees, 0f, eased);

                if (normalized >= 1f)
                {
                    currentPitchDegrees = 0f;
                    currentWaveBlend = 0f;
                    currentWaveOscDegrees = 0f;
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

        private void ApplyCurrentPose()
        {
            if (!hasCachedBones)
            {
                return;
            }

            // Smooth cosine-based breathing starts at 0 with zero pop (0 = exhale rest, 1 = gentle inhale).
            var breath01 = 0f;
            if (enableIdleBreathing && breathingCycleSeconds > 0.1f && breathingAmplitudeDegrees > 0f)
            {
                var omega = (2f * Mathf.PI) / breathingCycleSeconds;
                breath01 = 0.5f * (1f - Mathf.Cos(breathingElapsedSeconds * omega));
            }

            var breathPitchDegrees = breathingAmplitudeDegrees * breath01;

            // Torso inhale lifts chest upright (-X pitch moves +Y slightly back/up).
            var spineWeight = chestBone.IsValid ? 0.30f : 1.0f;
            ApplyNormalizedDelta(
                spineBone,
                Quaternion.AngleAxis(-breathPitchDegrees * spineWeight, Vector3.right)
            );
            ApplyNormalizedDelta(
                chestBone,
                Quaternion.AngleAxis(-breathPitchDegrees * 0.70f, Vector3.right)
            );

            // Shoulders subtly lift on inhale (-Z lifts Left -X up; +Z lifts Right +X up).
            var shoulderBreathDegrees = breathPitchDegrees * 0.65f;
            ApplyNormalizedDelta(
                leftShoulderBone,
                Quaternion.AngleAxis(-shoulderBreathDegrees, Vector3.forward)
            );
            ApplyNormalizedDelta(
                rightShoulderBone,
                Quaternion.AngleAxis(
                    shoulderBreathDegrees * (1f - 0.5f * currentWaveBlend) + (4f * currentWaveBlend),
                    Vector3.forward
                )
            );

            // Head combines bounded nod pitch (+X chin down) with gentle breathing stabilization.
            var totalHeadPitch = (currentPitchDegrees * nodPitchSign) + (breathPitchDegrees * 0.35f);
            ApplyNormalizedDelta(headBone, Quaternion.AngleAxis(totalHeadPitch, Vector3.right));

            // Base relaxed arm deltas in normalized T-Pose frame (+X right, -X left, +Y up, +Z forward).
            Quaternion baseLeftUpperDelta;
            Quaternion baseLeftLowerDelta;
            Quaternion baseRightUpperDelta;
            Quaternion baseRightLowerDelta;

            if (applyRelaxedDefaultPose)
            {
                // LeftUpperArm (-X): +Z drops arm downward toward -Y; -X tilts lowered arm slightly forward (+Z).
                baseLeftUpperDelta =
                    Quaternion.AngleAxis(-armForwardAngleDegrees, Vector3.right) *
                    Quaternion.AngleAxis(armDropAngleDegrees, Vector3.forward);
                // LeftLowerArm (-X): +Y bends forearm naturally forward (+Z).
                baseLeftLowerDelta = Quaternion.AngleAxis(elbowBendDegrees, Vector3.up);

                // RightUpperArm (+X): -Z drops arm downward toward -Y; -X tilts lowered arm slightly forward (+Z).
                baseRightUpperDelta =
                    Quaternion.AngleAxis(-armForwardAngleDegrees, Vector3.right) *
                    Quaternion.AngleAxis(-armDropAngleDegrees, Vector3.forward);
                // RightLowerArm (+X): -Y bends forearm naturally forward (+Z).
                baseRightLowerDelta = Quaternion.AngleAxis(-elbowBendDegrees, Vector3.up);
            }
            else
            {
                baseLeftUpperDelta = Quaternion.identity;
                baseLeftLowerDelta = Quaternion.identity;
                baseRightUpperDelta = Quaternion.identity;
                baseRightLowerDelta = Quaternion.identity;
            }

            ApplyNormalizedDelta(leftUpperArmBone, baseLeftUpperDelta);
            ApplyNormalizedDelta(leftLowerArmBone, baseLeftLowerDelta);

            if (currentWaveBlend > 0.0001f)
            {
                // Right-hand wave apex (right-to-left composition):
                // 1) AngleAxis(-80, +X): externally rolls humerus so palm faces +Z forward and elbow bends up (+Y).
                // 2) AngleAxis(+8, +Z): lifts upper arm slightly above horizontal (+ gentle sympathetic sway).
                // 3) AngleAxis(-22, +Y): angles raised upper arm comfortably forward toward the learner.
                var upperArmSway = currentWaveOscDegrees * 0.15f;
                var waveRightUpperDelta =
                    Quaternion.AngleAxis(-waveUpperArmForwardDegrees, Vector3.up) *
                    Quaternion.AngleAxis(waveUpperArmLiftDegrees + upperArmSway, Vector3.forward) *
                    Quaternion.AngleAxis(-waveUpperArmExternalRollDegrees, Vector3.right);

                // RightLowerArm pure elbow hinge flexion around Y (stays strictly within anatomical range).
                var clampedElbowAngle = Mathf.Clamp(
                    waveElbowCenterDegrees + currentWaveOscDegrees,
                    25f,
                    125f
                );
                var waveRightLowerDelta = Quaternion.AngleAxis(-clampedElbowAngle, Vector3.up);

                ApplyNormalizedDelta(
                    rightUpperArmBone,
                    Quaternion.Slerp(baseRightUpperDelta, waveRightUpperDelta, currentWaveBlend)
                );
                ApplyNormalizedDelta(
                    rightLowerArmBone,
                    Quaternion.Slerp(baseRightLowerDelta, waveRightLowerDelta, currentWaveBlend)
                );
            }
            else
            {
                ApplyNormalizedDelta(rightUpperArmBone, baseRightUpperDelta);
                ApplyNormalizedDelta(rightLowerArmBone, baseRightLowerDelta);
            }

            poseAppliedToRig = true;
            if (phase == ActionPhase.Idle)
            {
                hasPendingPoseWrite = false;
            }
        }

        private bool CanPerformWave()
        {
            return rightUpperArmBone.IsValid && rightLowerArmBone.IsValid;
        }

        private void LogMissingWaveBonesOnce()
        {
            if (waveFallbackLogged)
            {
                return;
            }

            waveFallbackLogged = true;
            Debug.LogWarning(
                "VrmActionController: RightUpperArm/RightLowerArm bone missing on avatar; falling back from 'wave' to 'idle'.",
                this
            );
        }

        private bool EnsureBonesBound()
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

            if (boundInstance == instance && hasCachedBones)
            {
                return true;
            }

            if (boundInstance != null && boundInstance != instance)
            {
                RestoreCachedBonesToRawInitialPoseIfLoaded();
                ClearCachedBones();
            }

            var animator = instance.GetComponent<Animator>();
            var hasValidHumanAnimator = animator != null &&
                animator.avatar != null &&
                animator.avatar.isValid &&
                animator.avatar.isHuman;
            var invRootRotation = Quaternion.Inverse(instance.transform.rotation);

            headBone = CaptureBone(instance, animator, hasValidHumanAnimator, HumanBodyBones.Head, invRootRotation);
            spineBone = CaptureBone(instance, animator, hasValidHumanAnimator, HumanBodyBones.Spine, invRootRotation);
            chestBone = CaptureBone(instance, animator, hasValidHumanAnimator, HumanBodyBones.Chest, invRootRotation);
            leftShoulderBone = CaptureBone(instance, animator, hasValidHumanAnimator, HumanBodyBones.LeftShoulder, invRootRotation);
            rightShoulderBone = CaptureBone(instance, animator, hasValidHumanAnimator, HumanBodyBones.RightShoulder, invRootRotation);
            leftUpperArmBone = CaptureBone(instance, animator, hasValidHumanAnimator, HumanBodyBones.LeftUpperArm, invRootRotation);
            rightUpperArmBone = CaptureBone(instance, animator, hasValidHumanAnimator, HumanBodyBones.RightUpperArm, invRootRotation);
            leftLowerArmBone = CaptureBone(instance, animator, hasValidHumanAnimator, HumanBodyBones.LeftLowerArm, invRootRotation);
            rightLowerArmBone = CaptureBone(instance, animator, hasValidHumanAnimator, HumanBodyBones.RightLowerArm, invRootRotation);

            var boundAny = headBone.IsValid ||
                spineBone.IsValid ||
                chestBone.IsValid ||
                leftUpperArmBone.IsValid ||
                rightUpperArmBone.IsValid;
            if (!boundAny)
            {
                return false;
            }

            boundInstance = instance;
            hasCachedBones = true;
            return true;
        }

        private static CachedBone CaptureBone(
            Vrm10Instance instance,
            Animator animator,
            bool hasValidHumanAnimator,
            HumanBodyBones boneType,
            Quaternion invRootRotation
        )
        {
            Transform bone = null;
            if (!instance.TryGetBoneTransform(boneType, out bone) || bone == null)
            {
                if (hasValidHumanAnimator)
                {
                    bone = animator.GetBoneTransform(boneType);
                }
            }

            if (bone == null)
            {
                return default;
            }

            return new CachedBone
            {
                Bone = bone,
                InitialLocalRotation = bone.localRotation,
                InitialRootRelativeRotation = invRootRotation * bone.rotation,
                IsBound = true,
            };
        }

        private static void ApplyNormalizedDelta(in CachedBone cached, Quaternion normalizedDelta)
        {
            if (!cached.IsValid)
            {
                return;
            }

            // Conjugate normalized T-Pose delta into the bone's initial local frame (same math as
            // Vrm10ControlBone.ProcessRecursively), keeping rotation axes aligned across the hierarchy.
            var localDelta = Quaternion.Inverse(cached.InitialRootRelativeRotation) *
                normalizedDelta *
                cached.InitialRootRelativeRotation;
            cached.Bone.localRotation = cached.InitialLocalRotation * localDelta;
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
            startWaveBlend = 0f;
            currentWaveBlend = 0f;
            startWaveOscDegrees = 0f;
            currentWaveOscDegrees = 0f;
            waveIntensityScale = 1f;
            activeAction = AvatarActions.Idle;
            hasPendingPoseWrite = false;
        }

        private void CleanupForTeardown()
        {
            ResetState();
            RestoreCachedBonesToRawInitialPoseIfLoaded();
            ClearCachedBones();
        }

        private void RestoreCachedBonesToRawInitialPoseIfLoaded()
        {
            if (!Application.isPlaying || !hasCachedBones)
            {
                return;
            }

            RestoreBoneIfLoaded(headBone);
            RestoreBoneIfLoaded(spineBone);
            RestoreBoneIfLoaded(chestBone);
            RestoreBoneIfLoaded(leftShoulderBone);
            RestoreBoneIfLoaded(rightShoulderBone);
            RestoreBoneIfLoaded(leftUpperArmBone);
            RestoreBoneIfLoaded(rightUpperArmBone);
            RestoreBoneIfLoaded(leftLowerArmBone);
            RestoreBoneIfLoaded(rightLowerArmBone);
            poseAppliedToRig = false;
        }

        private static void RestoreBoneIfLoaded(in CachedBone cached)
        {
            if (!cached.IsValid || !cached.Bone.gameObject.scene.isLoaded)
            {
                return;
            }

            try
            {
                cached.Bone.localRotation = cached.InitialLocalRotation;
            }
            catch (Exception)
            {
                // Ignore teardown races if the avatar hierarchy was already destroyed.
            }
        }

        private void ClearCachedBones()
        {
            boundInstance = null;
            hasCachedBones = false;
            poseAppliedToRig = false;
            waveFallbackLogged = false;
            headBone = default;
            spineBone = default;
            chestBone = default;
            leftShoulderBone = default;
            rightShoulderBone = default;
            leftUpperArmBone = default;
            rightUpperArmBone = default;
            leftLowerArmBone = default;
            rightLowerArmBone = default;
        }
    }
}
