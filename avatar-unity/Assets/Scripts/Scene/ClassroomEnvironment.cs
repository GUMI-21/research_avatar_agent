using System;
using ResearchAvatarAgent.UI;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace ResearchAvatarAgent.Scene
{
    public sealed class ClassroomEnvironment : MonoBehaviour
    {
        private const float BlackboardPixelsPerMeter = 1000f;
        private const float BlackboardSafeWidthMeters = 1.35f;
        private const float BlackboardSurfaceOffsetMeters = 0.005f;
        private const int MaxTeacherNoteChars = 128;

        private const string DefaultBoardHeader = "Avatar Kana Classroom";
        private const string DefaultBoardFocus = "Ready for Lesson";
        private const string DefaultBoardNote = "Select a lesson and policy to begin.";
        [SerializeField]
        private Transform avatarRoot;

        [SerializeField]
        private Camera sceneCamera;

        [Header("Camera Framing (1.0x Native Portrait)")]
        [SerializeField]
        [Tooltip("Camera world position; placed 5.0m in front of the avatar (z=0.8) to avoid podium distortion.")]
        private Vector3 cameraPosition = new Vector3(0f, 1.52f, -4.2f);

        [SerializeField]
        [Tooltip("Camera look-at target centering the avatar's upper body and head above the podium.")]
        private Vector3 cameraLookTarget = new Vector3(0f, 1.32f, 0.8f);

        [SerializeField, Range(10f, 60f)]
        [Tooltip("Vertical FOV (~17.2 deg gives ~1.51m visible height at the avatar plane at 1.0x Game scale).")]
        private float cameraFieldOfView = 17.2f;

        [Header("Blackboard Framing")]
        [SerializeField]
        [Tooltip("Blackboard center on the z=2.4 back wall so its bottom aligns neatly with the podium top.")]
        private Vector3 blackboardPosition = new Vector3(0f, 1.66f, 2.4f);

        [SerializeField]
        [Tooltip("Blackboard scale sized for the 17.2 deg portrait shot with clean wall margins around all edges.")]
        private Vector3 blackboardScale = new Vector3(2.5f, 1.05f, 0.08f);

        private Transform environmentRoot;
        private Canvas blackboardCanvas;
        private TextMeshProUGUI blackboardHeaderText;
        private TextMeshProUGUI blackboardFocusText;
        private TextMeshProUGUI blackboardNoteText;

        // Cache latest chalk text so calls before Start() apply cleanly once the overlay builds.
        private string pendingHeader = DefaultBoardHeader;
        private string pendingFocus = DefaultBoardFocus;
        private string pendingNote = DefaultBoardNote;

        /// <summary>
        /// Updates the World-Space chalk text on the classroom blackboard's upper-center safe zone
        /// (above the avatar's head and clear of left/right HUD panels).
        /// </summary>
        public void UpdateBlackboard(string header, string focusItem, string teacherNote)
        {
            pendingHeader = string.IsNullOrWhiteSpace(header)
                ? DefaultBoardHeader
                : NormalizeSingleLine(header, 56);
            pendingFocus = string.IsNullOrWhiteSpace(focusItem)
                ? DefaultBoardFocus
                : NormalizeSingleLine(focusItem, 32);
            pendingNote = string.IsNullOrWhiteSpace(teacherNote)
                ? string.Empty
                : NormalizeTeacherNote(teacherNote, MaxTeacherNoteChars);

            ApplyBlackboardText();
        }

        /// <summary>
        /// Restores the classroom blackboard to its clean initial welcome state.
        /// </summary>
        public void ResetBlackboard()
        {
            UpdateBlackboard(DefaultBoardHeader, DefaultBoardFocus, DefaultBoardNote);
        }

        private void Start()
        {
            // Runtime geometry uses local coordinates, so its root must be the world origin.
            transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
            transform.localScale = Vector3.one;
            BuildEnvironment();
            PositionPresentation();
        }

        private void BuildEnvironment()
        {
            // Runtime primitives keep the baseline scene reproducible without external assets.
            environmentRoot = new GameObject("Classroom").transform;
            environmentRoot.SetParent(transform, false);

            CreateBox(
                "Floor",
                new Vector3(0f, -0.05f, -1f),
                new Vector3(8f, 0.1f, 8f),
                new Color(0.48f, 0.52f, 0.55f)
            );
            CreateBox(
                "Back Wall",
                new Vector3(0f, 2.25f, 2.5f),
                new Vector3(8f, 4.5f, 0.1f),
                new Color(0.88f, 0.89f, 0.86f)
            );
            CreateBox(
                "Left Wall",
                new Vector3(-4f, 2.25f, -1f),
                new Vector3(0.1f, 4.5f, 7f),
                new Color(0.82f, 0.86f, 0.88f)
            );
            CreateBox(
                "Right Wall",
                new Vector3(4f, 2.25f, -1f),
                new Vector3(0.1f, 4.5f, 7f),
                new Color(0.82f, 0.86f, 0.88f)
            );
            CreateBox(
                "Blackboard",
                blackboardPosition,
                blackboardScale,
                new Color(0.05f, 0.20f, 0.16f)
            );
            BuildBlackboardOverlay();
            CreateBox(
                "Podium",
                new Vector3(0f, 0.55f, 0f),
                new Vector3(1.5f, 1.1f, 0.55f),
                new Color(0.42f, 0.25f, 0.14f)
            );

            RenderSettings.ambientLight = new Color(0.62f, 0.65f, 0.68f);
        }

        private void PositionPresentation()
        {
            // Unity uses +Z as forward; rotate the avatar to face the camera at -Z.
            if (avatarRoot != null)
            {
                avatarRoot.SetPositionAndRotation(
                    new Vector3(0f, 0f, 0.8f),
                    Quaternion.Euler(0f, 180f, 0f)
                );
            }
            else
            {
                Debug.LogWarning("Classroom requires an Avatar Root assignment.", this);
            }

            // Unity objects use an overloaded null check, which is not respected by ??=.
            if (sceneCamera == null)
            {
                sceneCamera = Camera.main;
            }
            if (sceneCamera == null)
            {
                sceneCamera = FindFirstObjectByType<Camera>();
            }
            if (sceneCamera == null)
            {
                Debug.LogWarning("Classroom requires a scene camera.", this);
                return;
            }

            // Frame the avatar's upper body above the podium and the scaled blackboard cleanly at 1.0x scale.
            sceneCamera.transform.position = cameraPosition;
            sceneCamera.transform.LookAt(cameraLookTarget);
            sceneCamera.fieldOfView = Mathf.Clamp(cameraFieldOfView, 10f, 60f);
            sceneCamera.backgroundColor = new Color(0.78f, 0.84f, 0.88f);
            if (blackboardCanvas != null)
            {
                blackboardCanvas.worldCamera = sceneCamera;
            }
        }

        private void BuildBlackboardOverlay()
        {
            if (TMP_Settings.instance == null || TMP_Settings.defaultFontAsset == null)
            {
                return;
            }

            // Place the World-Space Canvas just in front of the blackboard (-Z face toward camera).
            // With identity rotation, local +X/+Y align with the +Z-facing camera's right/up so text is unmirrored.
            var canvasObject = new GameObject("Blackboard Canvas", typeof(RectTransform), typeof(Canvas));
            var canvasRect = canvasObject.GetComponent<RectTransform>();
            canvasRect.SetParent(environmentRoot, false);
            canvasRect.localPosition = new Vector3(
                blackboardPosition.x,
                blackboardPosition.y,
                blackboardPosition.z - blackboardScale.z * 0.5f - BlackboardSurfaceOffsetMeters
            );
            canvasRect.localRotation = Quaternion.identity;
            canvasRect.sizeDelta = new Vector2(
                Mathf.Max(0.5f, blackboardScale.x) * BlackboardPixelsPerMeter,
                Mathf.Max(0.5f, blackboardScale.y) * BlackboardPixelsPerMeter
            );
            canvasRect.localScale = Vector3.one / BlackboardPixelsPerMeter;

            blackboardCanvas = canvasObject.GetComponent<Canvas>();
            blackboardCanvas.renderMode = RenderMode.WorldSpace;
            blackboardCanvas.sortingOrder = 1;

            // Keep chalk writing inside the upper-center safe zone (~top 44% height, 1.35m centered width)
            // so left/right HUD panels and the avatar's head/shoulders never occlude lesson content.
            var safeWidthFraction = Mathf.Clamp(
                BlackboardSafeWidthMeters / Mathf.Max(0.5f, blackboardScale.x),
                0.35f,
                0.92f
            );
            var sideMargin = (1f - safeWidthFraction) * 0.5f;
            var safeZone = DemoUiFactory.CreateRect("Chalk Safe Zone", canvasRect);
            DemoUiFactory.SetRect(
                safeZone,
                new Vector2(sideMargin, 0.54f),
                new Vector2(1f - sideMargin, 0.96f),
                Vector2.zero,
                Vector2.zero
            );
            safeZone.gameObject.AddComponent<RectMask2D>();

            blackboardHeaderText = DemoUiFactory.CreateText(
                "Lesson Header",
                safeZone,
                pendingHeader,
                40f,
                new Color(0.969f, 0.890f, 0.588f),
                TextAlignmentOptions.Center
            );
            blackboardHeaderText.textWrappingMode = TextWrappingModes.NoWrap;
            blackboardHeaderText.overflowMode = TextOverflowModes.Ellipsis;
            DemoUiFactory.SetRect(
                blackboardHeaderText.rectTransform,
                new Vector2(0.02f, 0.78f),
                new Vector2(0.98f, 1.00f),
                Vector2.zero,
                Vector2.zero
            );

            blackboardFocusText = DemoUiFactory.CreateText(
                "Focus Kana",
                safeZone,
                pendingFocus,
                74f,
                new Color(0.957f, 0.965f, 0.933f),
                TextAlignmentOptions.Center
            );
            blackboardFocusText.fontStyle = FontStyles.Bold;
            blackboardFocusText.textWrappingMode = TextWrappingModes.NoWrap;
            blackboardFocusText.overflowMode = TextOverflowModes.Ellipsis;
            DemoUiFactory.SetRect(
                blackboardFocusText.rectTransform,
                new Vector2(0.02f, 0.42f),
                new Vector2(0.98f, 0.78f),
                Vector2.zero,
                Vector2.zero
            );

            blackboardNoteText = DemoUiFactory.CreateText(
                "Teacher Note",
                safeZone,
                pendingNote,
                32f,
                new Color(0.922f, 0.941f, 0.894f),
                TextAlignmentOptions.Top
            );
            blackboardNoteText.overflowMode = TextOverflowModes.Ellipsis;
            blackboardNoteText.maxVisibleLines = 3;
            DemoUiFactory.SetRect(
                blackboardNoteText.rectTransform,
                new Vector2(0.02f, 0.00f),
                new Vector2(0.98f, 0.42f),
                Vector2.zero,
                Vector2.zero
            );

            ApplyBlackboardText();
        }

        private void ApplyBlackboardText()
        {
            if (blackboardHeaderText != null)
            {
                blackboardHeaderText.SetText(pendingHeader);
            }

            if (blackboardFocusText != null)
            {
                blackboardFocusText.SetText(pendingFocus);
            }

            if (blackboardNoteText != null)
            {
                blackboardNoteText.SetText(pendingNote);
            }
        }

        private static string NormalizeSingleLine(string value, int maxChars)
        {
            var collapsed = CollapseWhitespace(value);
            return collapsed.Length <= maxChars
                ? collapsed
                : collapsed.Substring(0, maxChars - 3).TrimEnd() + "...";
        }

        private static string NormalizeTeacherNote(string value, int maxChars)
        {
            var collapsed = CollapseWhitespace(value);
            if (collapsed.Length <= maxChars)
            {
                return collapsed;
            }

            // Prefer trimming at a word boundary for clean chalkboard notes.
            var cut = collapsed.LastIndexOf(' ', Math.Min(maxChars - 3, collapsed.Length - 1));
            var length = cut >= maxChars / 2 ? cut : maxChars - 3;
            return collapsed.Substring(0, length).TrimEnd() + "...";
        }

        private static string CollapseWhitespace(string value)
        {
            if (string.IsNullOrWhiteSpace(value))
            {
                return string.Empty;
            }

            var chars = new char[value.Length];
            var count = 0;
            var inSpace = false;
            for (var i = 0; i < value.Length; i++)
            {
                var c = value[i];
                if (char.IsWhiteSpace(c))
                {
                    if (count > 0 && !inSpace)
                    {
                        chars[count++] = ' ';
                        inSpace = true;
                    }
                }
                else
                {
                    chars[count++] = c;
                    inSpace = false;
                }
            }

            if (count > 0 && chars[count - 1] == ' ')
            {
                count--;
            }

            return new string(chars, 0, count);
        }

        private void CreateBox(
            string objectName,
            Vector3 position,
            Vector3 scale,
            Color color
        )
        {
            var item = GameObject.CreatePrimitive(PrimitiveType.Cube);
            item.name = objectName;
            item.transform.SetParent(environmentRoot, false);
            item.transform.localPosition = position;
            item.transform.localScale = scale;

            var shader = Shader.Find("Universal Render Pipeline/Lit") ??
                         Shader.Find("Standard");
            item.GetComponent<Renderer>().material = new Material(shader)
            {
                color = color,
            };
        }
    }
}
