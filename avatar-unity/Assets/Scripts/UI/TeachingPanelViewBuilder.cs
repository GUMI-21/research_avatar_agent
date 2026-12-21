using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace ResearchAvatarAgent.UI
{
    /// <summary>
    /// Builds the bottom-left Teaching Control panel on the shared Demo Canvas without
    /// obstructing LLM Settings (top-left), the 3D VRM avatar (center), or Chat Panel (right).
    /// Runs at execution order -80, strictly after ChatPanelViewBuilder (-100) and
    /// LlmConfigPanelViewBuilder (-90).
    /// </summary>
    [DefaultExecutionOrder(-80)]
    [RequireComponent(typeof(TeachingPanelController))]
    public sealed class TeachingPanelViewBuilder : MonoBehaviour
    {
        private void Awake()
        {
            var canvas = GetComponentInChildren<Canvas>();
            if (canvas == null)
            {
                Debug.LogError("Teaching control panel requires the demo Canvas.", this);
                enabled = false;
                return;
            }

            var panel = DemoUiFactory.CreatePanel(
                "Teaching Control Panel",
                canvas.transform,
                new Color(0.08f, 0.10f, 0.13f, 0.94f)
            );
            // Occupy bottom-left slot directly beneath LLM Settings (0.48..0.92).
            Place(panel, 0.02f, 0.08f, 0.32f, 0.45f);

            var title = DemoUiFactory.CreateText(
                "Title",
                panel.transform,
                "Teaching Control",
                21f,
                Color.white,
                TextAlignmentOptions.MidlineLeft
            );
            Place(title, 0.05f, 0.88f, 0.95f, 0.97f);

            // Side-by-side Mode (left) and Policy (right) dropdowns to avoid crowding the panel.
            CreateLabel(panel.transform, "Mode", 0.05f, 0.80f, 0.48f, 0.87f);
            var modeDropdown = CreateCompactDropdown("Mode", panel.transform);
            Place(modeDropdown, 0.05f, 0.67f, 0.48f, 0.79f);

            CreateLabel(panel.transform, "Policy", 0.52f, 0.80f, 0.95f, 0.87f);
            var policyDropdown = CreateCompactDropdown("Policy", panel.transform);
            Place(policyDropdown, 0.52f, 0.67f, 0.95f, 0.79f);

            CreateLabel(panel.transform, "Lesson", 0.05f, 0.58f, 0.95f, 0.65f);
            var lessonDropdown = CreateCompactDropdown("Lesson", panel.transform);
            Place(lessonDropdown, 0.05f, 0.45f, 0.95f, 0.57f);

            // Five compact action buttons aligned across [0.05, 0.95] with 0.015 gaps (width 0.168 each).
            var bindButton = CreateActionButton(
                "Bind",
                panel.transform,
                "Bind",
                new Color(0.08f, 0.48f, 0.50f)
            );
            Place(bindButton, 0.050f, 0.31f, 0.218f, 0.42f);

            var previewButton = CreateActionButton(
                "Preview Nod",
                panel.transform,
                "Nod",
                new Color(0.18f, 0.42f, 0.62f)
            );
            Place(previewButton, 0.233f, 0.31f, 0.401f, 0.42f);

            var waveButton = CreateActionButton(
                "Preview Wave",
                panel.transform,
                "Wave",
                new Color(0.24f, 0.48f, 0.68f)
            );
            Place(waveButton, 0.416f, 0.31f, 0.584f, 0.42f);

            var resetButton = CreateActionButton(
                "Reset",
                panel.transform,
                "Reset",
                new Color(0.34f, 0.39f, 0.45f)
            );
            Place(resetButton, 0.599f, 0.31f, 0.767f, 0.42f);

            var cancelButton = CreateActionButton(
                "Cancel",
                panel.transform,
                "Cancel",
                new Color(0.62f, 0.22f, 0.22f)
            );
            Place(cancelButton, 0.782f, 0.31f, 0.950f, 0.42f);

            var statusCard = DemoUiFactory.CreatePanel(
                "Status Box",
                panel.transform,
                new Color(0.12f, 0.15f, 0.19f, 0.92f)
            );
            statusCard.gameObject.AddComponent<RectMask2D>();
            Place(statusCard, 0.05f, 0.03f, 0.95f, 0.28f);

            var statusText = DemoUiFactory.CreateText(
                "Status",
                statusCard.transform,
                "Initializing teaching controls...",
                12.5f,
                new Color(0.82f, 0.86f, 0.90f),
                TextAlignmentOptions.TopLeft
            );
            statusText.overflowMode = TextOverflowModes.Ellipsis;
            DemoUiFactory.SetRect(
                statusText.rectTransform,
                Vector2.zero,
                Vector2.one,
                new Vector2(8f, 4f),
                new Vector2(-8f, -4f)
            );

            GetComponent<TeachingPanelController>().Bind(
                modeDropdown,
                lessonDropdown,
                bindButton,
                previewButton,
                resetButton,
                cancelButton,
                statusText,
                waveButton,
                policyDropdown
            );
        }

        private static TMP_Dropdown CreateCompactDropdown(string name, Transform parent)
        {
            var dropdown = DemoUiFactory.CreateDropdown(name, parent);
            if (dropdown.captionText != null)
            {
                dropdown.captionText.fontSize = 14f;
                dropdown.captionText.textWrappingMode = TextWrappingModes.NoWrap;
                dropdown.captionText.overflowMode = TextOverflowModes.Ellipsis;
            }

            if (dropdown.itemText != null)
            {
                dropdown.itemText.fontSize = 14f;
                dropdown.itemText.textWrappingMode = TextWrappingModes.NoWrap;
                dropdown.itemText.overflowMode = TextOverflowModes.Ellipsis;
            }

            return dropdown;
        }

        private static Button CreateActionButton(
            string name,
            Transform parent,
            string label,
            Color backgroundColor
        )
        {
            var button = DemoUiFactory.CreateButton(name, parent, label, backgroundColor);
            var labelText = button.GetComponentInChildren<TMP_Text>();
            if (labelText != null)
            {
                // Keep all five compact action buttons on a single line without wrapping.
                labelText.fontSize = 14f;
                labelText.textWrappingMode = TextWrappingModes.NoWrap;
                labelText.overflowMode = TextOverflowModes.Ellipsis;
            }

            return button;
        }

        private static void CreateLabel(
            Transform parent,
            string value,
            float minX,
            float minY,
            float maxX,
            float maxY
        )
        {
            var label = DemoUiFactory.CreateText(
                $"{value} Label",
                parent,
                value,
                13.5f,
                new Color(0.82f, 0.85f, 0.88f)
            );
            Place(label, minX, minY, maxX, maxY);
        }

        private static void Place(
            Component component,
            float minX,
            float minY,
            float maxX,
            float maxY
        )
        {
            DemoUiFactory.SetRect(
                (RectTransform)component.transform,
                new Vector2(minX, minY),
                new Vector2(maxX, maxY),
                Vector2.zero,
                Vector2.zero
            );
        }
    }
}
