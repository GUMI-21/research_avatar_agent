using System;
using System.Collections.Generic;
using ResearchAvatarAgent.Api;
using UniVRM10;
using UnityEngine;

namespace ResearchAvatarAgent.Avatar
{
    /// <summary>
    /// Smoothly drives UniVRM 1.0 semantic emotion expressions from validated backend controls.
    ///
    /// Unity lifecycle & UniVRM update-order assumption:
    /// - Vrm10Instance uses [DefaultExecutionOrder(11000)] and defaults to UpdateType.LateUpdate,
    ///   where Vrm10Runtime.Process() validates input weights and writes them to BlendShapes.
    /// - This controller updates Runtime.Expression.SetWeight(...) in Update() (order 0), so
    ///   newly interpolated weights are applied by UniVRM in the same frame's LateUpdate().
    /// - Only the 6 semantic emotion channels (neutral/happy/sad/angry/relaxed/surprised) are
    ///   managed here; procedural Blink, LookAt and Mouth channels remain untouched.
    /// </summary>
    public sealed class VrmExpressionController : MonoBehaviour
    {
        private const int MaxDurationMs = 60000;

        private static readonly ExpressionKey[] ManagedEmotionKeys =
        {
            ExpressionKey.Neutral,
            ExpressionKey.Happy,
            ExpressionKey.Sad,
            ExpressionKey.Angry,
            ExpressionKey.Relaxed,
            ExpressionKey.Surprised,
        };

        private enum TransitionPhase
        {
            Idle,
            FadeIn,
            Hold,
            FadeOut,
        }

        [SerializeField]
        [Tooltip("Optional VrmAvatarLoader providing the runtime-loaded Vrm10Instance.")]
        private VrmAvatarLoader avatarLoader;

        [SerializeField]
        [Tooltip("Optional direct Vrm10Instance reference when not using VrmAvatarLoader.")]
        private Vrm10Instance vrmInstance;

        [SerializeField, Min(0f)]
        private float fadeInSeconds = 0.2f;

        [SerializeField, Min(0f)]
        private float fadeOutSeconds = 0.35f;

        // Current live weights and interpolation snapshots for managed emotion keys only.
        private readonly Dictionary<ExpressionKey, float> currentWeights =
            new Dictionary<ExpressionKey, float>(ExpressionKey.Comparer);
        private readonly Dictionary<ExpressionKey, float> startWeights =
            new Dictionary<ExpressionKey, float>(ExpressionKey.Comparer);
        private readonly Dictionary<ExpressionKey, float> targetWeights =
            new Dictionary<ExpressionKey, float>(ExpressionKey.Comparer);

        private TransitionPhase phase = TransitionPhase.Idle;
        private float phaseElapsedSeconds;
        private float holdDurationSeconds;
        private ExpressionKey activeExpressionKey = ExpressionKey.Neutral;
        private bool isDirty;
        private bool buffersInitialized;

        // Cached active runtime handles; OnDisable/OnDestroy use only these cached handles
        // and never call Vrm10Instance.Runtime, avoiding UniVRM lazy MakeRuntime() during teardown.
        private Vrm10Instance boundInstance;
        private Vrm10RuntimeExpression boundExpression;

        public ExpressionKey ActiveExpressionKey => activeExpressionKey;
        public bool IsTransitioning => phase != TransitionPhase.Idle;

        private void Awake()
        {
            if (avatarLoader == null)
            {
                avatarLoader = GetComponent<VrmAvatarLoader>();
            }

            EnsureWeightBuffersInitialized();
        }

        public void Bind(Vrm10Instance instance)
        {
            if (vrmInstance != instance)
            {
                vrmInstance = instance;
                boundInstance = null;
                boundExpression = null;
            }

            EnsureWeightBuffersInitialized();
            isDirty = true;
        }

        public void ApplyControl(AvatarControlDto control)
        {
            if (control == null)
            {
                ApplyExpression(EmotionLabels.Neutral, 0f, 0);
                return;
            }

            ApplyExpression(control.expression, control.intensity, control.duration_ms);
        }

        public void ApplyControl(AvatarCommand control)
        {
            if (control == null)
            {
                ApplyExpression(EmotionLabels.Neutral, 0f, 0);
                return;
            }

            ApplyExpression(control.expression, control.intensity, control.duration_ms);
        }

        /// <summary>
        /// Applies a bounded semantic expression with smooth fade-in, duration_ms hold,
        /// and smooth fade-out back to neutral (all managed emotion weights at 0).
        /// Overwrites any in-progress transition cleanly from the current live weights.
        /// </summary>
        public void ApplyExpression(string expressionLabel, float intensity, int durationMs)
        {
            EnsureWeightBuffersInitialized();

            var clampedIntensity = (float.IsNaN(intensity) || float.IsInfinity(intensity))
                ? 0f
                : Mathf.Clamp01(intensity);
            var clampedDurationMs = Mathf.Clamp(durationMs, 0, MaxDurationMs);

            var requestedKey = MapSemanticExpression(expressionLabel);
            var runtimeExpression = TryGetRuntimeExpression();

            // If the loaded model does not define the requested channel, safely fall back to neutral.
            var resolvedKey = requestedKey;
            if (runtimeExpression != null && !SupportsExpressionKey(runtimeExpression, requestedKey))
            {
                resolvedKey = ExpressionKey.Neutral;
                clampedIntensity = 0f;
            }

            activeExpressionKey = resolvedKey;
            holdDurationSeconds = clampedDurationMs / 1000f;

            // Snapshot live weights so overwriting an active transition never snaps abruptly.
            SnapshotStartWeights();
            SetAllTargets(0f);

            // In VRM 1.0, resting neutral is represented by 0 weight across emotion clips;
            // only apply a non-zero target when intensity > 0 and duration > 0 (or non-neutral).
            var shouldHoldExpression = clampedIntensity > 0f &&
                (resolvedKey.Preset != ExpressionPreset.neutral || clampedDurationMs > 0);
            if (shouldHoldExpression)
            {
                targetWeights[resolvedKey] = clampedIntensity;
            }

            phaseElapsedSeconds = 0f;
            if (!shouldHoldExpression)
            {
                // Returning to neutral: fade out smoothly from whatever emotion was active.
                if (fadeOutSeconds <= 0f)
                {
                    ApplyTargetsImmediately();
                    phase = TransitionPhase.Idle;
                }
                else
                {
                    phase = TransitionPhase.FadeOut;
                }
            }
            else if (fadeInSeconds <= 0f)
            {
                ApplyTargetsImmediately();
                BeginHoldOrFadeOut();
            }
            else
            {
                phase = TransitionPhase.FadeIn;
            }

            isDirty = true;
        }

        public void ResetToNeutralImmediate()
        {
            EnsureWeightBuffersInitialized();
            ResetTransitionState();
            PushWeightsToRuntime();
        }

        private void Update()
        {
            EnsureWeightBuffersInitialized();
            if (phase == TransitionPhase.Idle)
            {
                if (isDirty)
                {
                    PushWeightsToRuntime();
                }

                return;
            }

            var deltaTime = Time.deltaTime;
            switch (phase)
            {
                case TransitionPhase.FadeIn:
                    phaseElapsedSeconds += deltaTime;
                    var inProgress = fadeInSeconds > 0f
                        ? Mathf.Clamp01(phaseElapsedSeconds / fadeInSeconds)
                        : 1f;
                    InterpolateWeights(inProgress);
                    PushWeightsToRuntime();
                    if (inProgress >= 1f)
                    {
                        BeginHoldOrFadeOut();
                    }
                    break;

                case TransitionPhase.Hold:
                    phaseElapsedSeconds += deltaTime;
                    if (isDirty)
                    {
                        PushWeightsToRuntime();
                    }
                    if (phaseElapsedSeconds >= holdDurationSeconds)
                    {
                        BeginFadeOutToNeutral();
                    }
                    break;

                case TransitionPhase.FadeOut:
                    phaseElapsedSeconds += deltaTime;
                    var outProgress = fadeOutSeconds > 0f
                        ? Mathf.Clamp01(phaseElapsedSeconds / fadeOutSeconds)
                        : 1f;
                    InterpolateWeights(outProgress);
                    PushWeightsToRuntime();
                    if (outProgress >= 1f)
                    {
                        activeExpressionKey = ExpressionKey.Neutral;
                        phase = TransitionPhase.Idle;
                        phaseElapsedSeconds = 0f;
                    }
                    break;
            }
        }

        private void OnDisable()
        {
            ResetCachedRuntimeForTeardown();
        }

        private void OnDestroy()
        {
            ResetCachedRuntimeForTeardown();
        }

        private void ResetTransitionState()
        {
            phase = TransitionPhase.Idle;
            phaseElapsedSeconds = 0f;
            holdDurationSeconds = 0f;
            activeExpressionKey = ExpressionKey.Neutral;
            ResetWeightBuffers();
            isDirty = false;
        }

        private void ResetCachedRuntimeForTeardown()
        {
            EnsureWeightBuffersInitialized();
            ResetTransitionState();

            // Never invoke instance.Runtime getter during OnDisable/OnDestroy; only zero
            // weights on an already-bound active expression handle while the scene is loaded.
            if (Application.isPlaying &&
                boundInstance != null &&
                boundExpression != null &&
                boundInstance.gameObject.scene.isLoaded)
            {
                try
                {
                    for (var i = 0; i < ManagedEmotionKeys.Length; i++)
                    {
                        boundExpression.SetWeight(ManagedEmotionKeys[i], 0f);
                    }
                }
                catch (Exception)
                {
                    // Ignore teardown ordering races if UniVRM disposed its runtime first.
                }
            }

            boundInstance = null;
            boundExpression = null;
        }

        private void BeginHoldOrFadeOut()
        {
            phaseElapsedSeconds = 0f;
            if (holdDurationSeconds > 0f)
            {
                phase = TransitionPhase.Hold;
            }
            else
            {
                BeginFadeOutToNeutral();
            }
        }

        private void BeginFadeOutToNeutral()
        {
            SnapshotStartWeights();
            SetAllTargets(0f);
            phaseElapsedSeconds = 0f;

            if (fadeOutSeconds <= 0f)
            {
                ApplyTargetsImmediately();
                activeExpressionKey = ExpressionKey.Neutral;
                phase = TransitionPhase.Idle;
                PushWeightsToRuntime();
            }
            else
            {
                phase = TransitionPhase.FadeOut;
            }
        }

        private void InterpolateWeights(float normalizedT)
        {
            // SmoothStep avoids linear mechanical starts/stops on facial blendshapes.
            var eased = Mathf.SmoothStep(0f, 1f, normalizedT);
            for (var i = 0; i < ManagedEmotionKeys.Length; i++)
            {
                var key = ManagedEmotionKeys[i];
                currentWeights[key] = Mathf.Lerp(startWeights[key], targetWeights[key], eased);
            }

            isDirty = true;
        }

        private void ApplyTargetsImmediately()
        {
            for (var i = 0; i < ManagedEmotionKeys.Length; i++)
            {
                var key = ManagedEmotionKeys[i];
                currentWeights[key] = targetWeights[key];
            }

            isDirty = true;
        }

        private void SnapshotStartWeights()
        {
            for (var i = 0; i < ManagedEmotionKeys.Length; i++)
            {
                var key = ManagedEmotionKeys[i];
                startWeights[key] = currentWeights[key];
            }
        }

        private void SetAllTargets(float weight)
        {
            for (var i = 0; i < ManagedEmotionKeys.Length; i++)
            {
                targetWeights[ManagedEmotionKeys[i]] = weight;
            }
        }

        private void EnsureWeightBuffersInitialized()
        {
            if (buffersInitialized)
            {
                return;
            }

            ResetWeightBuffers();
            buffersInitialized = true;
        }

        private void ResetWeightBuffers()
        {
            for (var i = 0; i < ManagedEmotionKeys.Length; i++)
            {
                var key = ManagedEmotionKeys[i];
                currentWeights[key] = 0f;
                startWeights[key] = 0f;
                targetWeights[key] = 0f;
            }
        }

        private void PushWeightsToRuntime()
        {
            var runtimeExpression = TryGetRuntimeExpression();
            if (runtimeExpression == null)
            {
                return;
            }

            for (var i = 0; i < ManagedEmotionKeys.Length; i++)
            {
                var key = ManagedEmotionKeys[i];
                runtimeExpression.SetWeight(key, currentWeights[key]);
            }

            isDirty = false;
        }

        private Vrm10RuntimeExpression TryGetRuntimeExpression()
        {
            if (!Application.isPlaying)
            {
                return null;
            }

            var instance = ResolveInstance();
            // Guard against destroyed Vrm10Instance, unloading scenes, or uninitialized VRM10Object.
            if (instance == null || instance.Vrm == null || !instance.gameObject.scene.isLoaded)
            {
                boundInstance = null;
                boundExpression = null;
                return null;
            }

            if (boundInstance == instance && boundExpression != null)
            {
                return boundExpression;
            }

            try
            {
                var runtime = instance.Runtime;
                var expression = runtime != null ? runtime.Expression : null;
                if (expression != null)
                {
                    boundInstance = instance;
                    boundExpression = expression;
                }

                return expression;
            }
            catch (Exception)
            {
                boundInstance = null;
                boundExpression = null;
                return null;
            }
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

        private static bool SupportsExpressionKey(
            Vrm10RuntimeExpression runtimeExpression,
            ExpressionKey targetKey
        )
        {
            var supported = runtimeExpression.ExpressionKeys;
            if (supported == null)
            {
                return false;
            }

            for (var i = 0; i < supported.Count; i++)
            {
                if (supported[i].Equals(targetKey))
                {
                    return true;
                }
            }

            return false;
        }

        public static ExpressionKey MapSemanticExpression(string expressionLabel)
        {
            if (string.IsNullOrWhiteSpace(expressionLabel))
            {
                return ExpressionKey.Neutral;
            }

            return expressionLabel.Trim().ToLowerInvariant() switch
            {
                EmotionLabels.Happy => ExpressionKey.Happy,
                EmotionLabels.Sad => ExpressionKey.Sad,
                EmotionLabels.Angry => ExpressionKey.Angry,
                EmotionLabels.Relaxed => ExpressionKey.Relaxed,
                EmotionLabels.Surprised => ExpressionKey.Surprised,
                _ => ExpressionKey.Neutral,
            };
        }
    }
}
