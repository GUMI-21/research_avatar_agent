# Avatar Unity

Unity client for the research avatar agent. It displays a local VRM avatar and
connects the avatar presentation layer to the FastAPI server.

## Environment

- Unity: 6000.3.15f1 (Unity 6.3 LTS)
- UniVRM: 0.131.0
- Primary avatar format: VRM 1.0
- Target platform for active Windows development and live integration: Windows Editor

## Project Structure

- `Assets/Scripts/`: shared C# code tracked by Git
- `Assets/Scenes/`: shared Unity scenes tracked by Git
- `Assets/Models/`: local VRM files and generated imports, ignored by Git
- `Packages/`: dependency declarations tracked by Git
- `ProjectSettings/`: shared Unity project settings tracked by Git
- `Library/`, `Temp/`, `Logs/`: generated Unity data ignored by Git

Unity `.meta` files provide stable GUIDs for assets. Commit them together with
tracked scripts and scenes. Model `.meta` files remain ignored with the models.

## Local Setup

1. Open this directory as a project from Unity Hub.
2. Confirm that a valid Unity Personal license is active.
3. Use `Window > TextMeshPro > Import TMP Essential Resources` once.
4. Copy a permitted VRM model to `Assets/Models/`.
5. Use VRM 1.0 when possible.
6. Do not commit local models unless their license explicitly permits it.
7. Create an empty `ClassroomRoot`, add `ClassroomEnvironment`, and assign the
   Avatar root object.
8. Create an empty `DemoUIRoot` and add `LlmConfigPanelViewBuilder`; required
   chat and API components are added automatically.

The current loader expects `Assets/Models/male1.vrm` by default. The file name
will be configurable from the Unity Inspector after the loader is added to a
shared scene. The classroom component uses the scene's Main Camera by default.

## Git Dependency Rules

Keep `Packages/manifest.json` and `Packages/packages-lock.json` in Git. They are
similar to Go's `go.mod` and `go.sum`: another computer uses them to restore
UniVRM. Downloaded package contents live in `Library/PackageCache` and are not
committed.

## Current Baseline

- Runtime loading supports local VRM 1.0 models.
- A reusable component builds the initial classroom environment.
- Legacy `UnityChatClient` connects to `POST /api/v1/unity/chat` and remains intact.
- `LlmConfigClient` loads provider presets and sends `X-Client-ID` (synced with `TeachingApiClient`, defaulting to `unity-local`) when applying runtime LLM settings.
- Provider/model settings, chat/history, and the bottom-left `Teaching Control` panel live under `Assets/Scripts/UI/` (auto-attached by `LlmConfigPanelViewBuilder` for zero-setup Play mode in existing scenes).
- `ClassroomEnvironment` frames a native 1.0x portrait view of the teacher above the podium with a proportionally scaled blackboard and Inspector-tunable framing fields.
- New teaching client & presentation scripts (U1–U4 + Phase 1 live polish) are implemented under
  `Assets/Scripts/Api/`, `Assets/Scripts/Avatar/`, and `Assets/Scripts/UI/` (verified in Windows Unity 6000.3.15f1 Editor):
  - `TeachingContracts.cs` / `TeachingApiClient.cs`: `X-Client-ID` scope, idempotent Native Agent reuse, course listing/binding, `/api/v1/avatar/chat` and `/api/v1/avatar/preview`.
  - `VrmExpressionController.cs` / `VrmActionController.cs` / `TeachingAvatarBridge.cs`: UniVRM 0.131.0 smoothed semantic expression weights, neutral reset, missing-channel fallback, default relaxed standing pose with subtle idle breathing, and preset `idle` / `nod` / `wave` actions.
  - `TeachingStreamContracts.cs` / `AvatarControlEventConsumer.cs` / `TeachingRunWebSocketClient.cs`: native `ClientWebSocket` `/api/v1/ws` client with main-thread dispatch, `resume_run` pagination, `command_id` deduplication, and fail-closed `expires_at` action drop.
  - `TeachingPanelViewBuilder.cs` / `TeachingPanelController.cs`: bottom-left `Teaching Control` panel supporting `Teaching (HTTP)` / `Teaching (WS)` / `Legacy` switching, course binding, quick `Nod` / `Wave` / `Reset` previews, and WS `Cancel`.

## Next Development Order

1. **Phase 2A**: Connect to the editable template teaching script and fixed expression policy (`neutral` / `rule_based` / `joint_llm`) to complete a full end-to-end kana lesson flow in Unity.
2. **Phase 2B**: Integrate policy-condition visibility/selection for controlled comparisons including the independent text emotion model (`adaptive`).
3. **Phase 3**: Add microphone ASR upload, TTS audio playback, UniVRM 1.0 lip-sync (`aa`/`ih`/`ou`/`ee`/`oh`), and `listening` / `thinking` / `speaking` avatar states.

The [Avatar plan](../docs/en/avatar_integration_plan.md) owns backend/Unity handoff
and the [research plan](../docs/en/research_plan.md) owns proposed comparisons.
Backend tests do not establish Unity compilation, scene binding or visual quality.

The local `AvatarDemo` scene currently references `male1` directly and is
ignored. A shared scene will replace it after runtime loading is verified.
