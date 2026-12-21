using System;
using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.UI;
#if UNITY_EDITOR
using UnityEditor;
#endif

namespace ResearchAvatarAgent.UI
{
    internal static partial class DemoUiFactory
    {
        private static readonly string[] CjkFallbackFontCandidates =
        {
            "Yu Gothic UI",
            "Meiryo",
            "Meiryo UI",
            "MS Gothic",
            "Microsoft YaHei UI",
            "Microsoft YaHei",
            "Hiragino Sans",
            "Hiragino Kaku Gothic ProN",
            "Noto Sans CJK JP",
            "Noto Sans CJK SC",
        };

        private static TMP_FontAsset runtimeCjkFallbackFont;
        private static Font runtimeCjkOsFont;
        private static TMP_FontAsset attachedHostFont;
        private static bool cjkFallbackAttempted;
        private static bool cleanupHooksRegistered;
        public static RectTransform CreateRect(string name, Transform parent)
        {
            var item = new GameObject(name, typeof(RectTransform));
            var rect = item.GetComponent<RectTransform>();
            rect.SetParent(parent, false);
            rect.localScale = Vector3.one;
            return rect;
        }

        public static void SetRect(
            RectTransform rect,
            Vector2 anchorMin,
            Vector2 anchorMax,
            Vector2 offsetMin,
            Vector2 offsetMax
        )
        {
            rect.anchorMin = anchorMin;
            rect.anchorMax = anchorMax;
            rect.offsetMin = offsetMin;
            rect.offsetMax = offsetMax;
        }

        public static Image CreatePanel(
            string name,
            Transform parent,
            Color color
        )
        {
            var image = CreateRect(name, parent).gameObject.AddComponent<Image>();
            image.color = color;
            return image;
        }

        public static TextMeshProUGUI CreateText(
            string name,
            Transform parent,
            string value,
            float fontSize,
            Color color,
            TextAlignmentOptions alignment = TextAlignmentOptions.Left
        )
        {
            var fontAsset = TMP_Settings.instance == null
                ? null
                : TMP_Settings.defaultFontAsset;
            if (fontAsset == null)
            {
                throw new InvalidOperationException(
                    "Import TextMeshPro Essential Resources before building the demo UI."
                );
            }

            EnsureRuntimeCjkFallback(fontAsset);

            var text = CreateRect(name, parent)
                .gameObject.AddComponent<TextMeshProUGUI>();
            text.text = value;
            text.font = fontAsset;
            text.fontSize = fontSize;
            text.color = color;
            text.alignment = alignment;
            text.textWrappingMode = TextWrappingModes.Normal;
            text.raycastTarget = false;
            return text;
        }

        public static Button CreateButton(
            string name,
            Transform parent,
            string label,
            Color backgroundColor
        )
        {
            var image = CreatePanel(name, parent, backgroundColor);
            var button = image.gameObject.AddComponent<Button>();
            button.targetGraphic = image;

            var colors = button.colors;
            colors.normalColor = Color.white;
            colors.highlightedColor = new Color(0.90f, 0.94f, 1f);
            colors.pressedColor = new Color(0.78f, 0.85f, 0.94f);
            button.colors = colors;

            var text = CreateText(
                "Label",
                button.transform,
                label,
                18f,
                Color.white,
                TextAlignmentOptions.Center
            );
            SetRect(
                text.rectTransform,
                Vector2.zero,
                Vector2.one,
                Vector2.zero,
                Vector2.zero
            );
            return button;
        }

        /// <summary>
        /// Idempotently attaches a runtime dynamic OS CJK/Japanese fallback TMP_FontAsset so
        /// hiragana/katakana and Chinese glyphs render cleanly without modifying .asset files on disk.
        /// All runtime objects use DontSave flags and are detached/destroyed on Play exit or app quit.
        /// </summary>
        private static void EnsureRuntimeCjkFallback(TMP_FontAsset hostFont)
        {
            if (hostFont == null || !Application.isPlaying)
            {
                return;
            }

            if (runtimeCjkFallbackFont != null)
            {
                AttachFallbackEntry(hostFont, runtimeCjkFallbackFont);
                return;
            }

            if (cjkFallbackAttempted)
            {
                return;
            }

            cjkFallbackAttempted = true;
            var installedFonts = Font.GetOSInstalledFontNames();
            if (installedFonts == null || installedFonts.Length == 0)
            {
                return;
            }

            for (var i = 0; i < CjkFallbackFontCandidates.Length; i++)
            {
                var matchedName = FindInstalledFontName(installedFonts, CjkFallbackFontCandidates[i]);
                if (matchedName == null)
                {
                    continue;
                }

                if (TryCreateDynamicFallback(matchedName, out var osFont, out var fallbackAsset))
                {
                    runtimeCjkOsFont = osFont;
                    runtimeCjkFallbackFont = fallbackAsset;
                    AttachFallbackEntry(hostFont, runtimeCjkFallbackFont);
                    RegisterFallbackCleanupHooks();
                    return;
                }
            }
        }

        private static string FindInstalledFontName(string[] installedFonts, string candidate)
        {
            for (var i = 0; i < installedFonts.Length; i++)
            {
                if (string.Equals(installedFonts[i], candidate, StringComparison.OrdinalIgnoreCase))
                {
                    return installedFonts[i];
                }
            }

            return null;
        }

        private static bool TryCreateDynamicFallback(
            string osFontName,
            out Font createdOsFont,
            out TMP_FontAsset createdAsset
        )
        {
            createdOsFont = null;
            createdAsset = null;

            try
            {
                // Prefer Unity 6 DynamicOS font loading first to avoid noisy FontEngine warnings
                // from Font.CreateDynamicFontFromOSFont wrappers on Windows system fonts.
                var dynamicOsAsset = TMP_FontAsset.CreateFontAsset(osFontName, "Regular");
                if (dynamicOsAsset != null)
                {
                    MarkRuntimeOnly(null, dynamicOsAsset);
                    createdAsset = dynamicOsAsset;
                    return true;
                }

                var osFont = Font.CreateDynamicFontFromOSFont(osFontName, 32);
                if (osFont != null)
                {
                    var asset = TMP_FontAsset.CreateFontAsset(osFont);
                    if (asset != null)
                    {
                        MarkRuntimeOnly(osFont, asset);
                        createdOsFont = osFont;
                        createdAsset = asset;
                        return true;
                    }

                    DestroyRuntimeObject(osFont);
                }
            }
            catch (Exception error)
            {
                Debug.LogWarning($"DemoUiFactory: failed to create CJK fallback '{osFontName}': {error.Message}");
            }

            return false;
        }

        private static void MarkRuntimeOnly(Font osFont, TMP_FontAsset fontAsset)
        {
            // Prevent Unity Editor from ever serializing runtime fallback assets into project .asset files.
            const HideFlags runtimeFlags = HideFlags.DontSaveInEditor | HideFlags.DontSaveInBuild;
            if (osFont != null)
            {
                osFont.hideFlags = runtimeFlags;
            }

            if (fontAsset == null)
            {
                return;
            }

            fontAsset.name = $"{fontAsset.name} (Runtime CJK Fallback)";
            fontAsset.hideFlags = runtimeFlags;
            if (fontAsset.material != null)
            {
                fontAsset.material.hideFlags = runtimeFlags;
            }

            if (fontAsset.atlasTextures != null)
            {
                for (var i = 0; i < fontAsset.atlasTextures.Length; i++)
                {
                    if (fontAsset.atlasTextures[i] != null)
                    {
                        fontAsset.atlasTextures[i].hideFlags = runtimeFlags;
                    }
                }
            }
        }

        private static void AttachFallbackEntry(TMP_FontAsset hostFont, TMP_FontAsset fallbackFont)
        {
            if (hostFont == null || fallbackFont == null)
            {
                return;
            }

            if (hostFont.fallbackFontAssetTable == null)
            {
                hostFont.fallbackFontAssetTable = new List<TMP_FontAsset>();
            }

            // Remove any stale null entries or duplicates before appending our runtime fallback.
            hostFont.fallbackFontAssetTable.RemoveAll(item => item == null || item == fallbackFont);
            hostFont.fallbackFontAssetTable.Add(fallbackFont);
            attachedHostFont = hostFont;
        }

        private static void RegisterFallbackCleanupHooks()
        {
            if (cleanupHooksRegistered)
            {
                return;
            }

            cleanupHooksRegistered = true;
            Application.quitting += CleanupRuntimeCjkFallback;
#if UNITY_EDITOR
            EditorApplication.playModeStateChanged += HandlePlayModeStateChanged;
#endif
        }

#if UNITY_EDITOR
        private static void HandlePlayModeStateChanged(PlayModeStateChange state)
        {
            if (state == PlayModeStateChange.ExitingPlayMode)
            {
                CleanupRuntimeCjkFallback();
            }
        }
#endif

        private static void CleanupRuntimeCjkFallback()
        {
            // Detach before destroying so LiberationSans SDF.asset stays completely clean on disk.
            if (attachedHostFont != null && attachedHostFont.fallbackFontAssetTable != null)
            {
                attachedHostFont.fallbackFontAssetTable.RemoveAll(
                    item => item == null || item == runtimeCjkFallbackFont
                );
            }

            attachedHostFont = null;

            if (runtimeCjkFallbackFont != null)
            {
                DestroyRuntimeObject(runtimeCjkFallbackFont);
                runtimeCjkFallbackFont = null;
            }

            if (runtimeCjkOsFont != null)
            {
                DestroyRuntimeObject(runtimeCjkOsFont);
                runtimeCjkOsFont = null;
            }

            cjkFallbackAttempted = false;
        }

        private static void DestroyRuntimeObject(UnityEngine.Object target)
        {
            if (target == null)
            {
                return;
            }

            if (Application.isPlaying)
            {
                UnityEngine.Object.Destroy(target);
            }
            else
            {
                UnityEngine.Object.DestroyImmediate(target);
            }
        }

    }
}
