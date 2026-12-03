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
- The Chat client connects to `POST /api/v1/unity/chat`.
- The LLM configuration client loads provider presets and applies a selection.
- Provider/model settings and chat/history panels already exist under `Assets/Scripts/UI/`.
- The current ChatResponse uses `request_id`, `emotion` and `avatar`. The new
  teaching API uses `run_id`, `avatar` and `fallback_reason`, and requires an
  owned Native Session with a course binding and the `X-Client-ID` header.
- No expression-weight driver, teaching client or executable Avatar event consumer
  is implemented. Existing DTO fields alone do not animate the model.

## Next Development Order

1. Add teaching Client/DTOs, course discovery/binding and Native Agent/Session setup
   against the existing APIs. Keep the legacy chat client compatible; changing
   only its URL or keeping the arbitrary `unity-demo` Session ID is insufficient.
2. Verify English-led kana text teaching and visible errors through `/api/v1/avatar/chat`.
3. Map validated semantic controls to supported VRM expressions, with bounded
   weights, smooth transitions, neutral reset and fallback for missing channels.
4. Add limited nodding with initial local-pose coordinates, UniVRM update-order
   checks and cancellation/destruction cleanup. Integrate the backend WebSocket
   `avatar_control` contract (`command_id`, `issued_at`/`expires_at`,
   `expired_action_policy=drop`) so replayed stale actions are not replayed.
5. Add neutral/rule/LLM/adaptive presentation conditions for controlled research
   evaluation. Speech/lip sync and independent affect providers follow the
   research plan.

The [Avatar plan](../docs/en/avatar_integration_plan.md) owns backend/Unity handoff
and the [research plan](../docs/en/research_plan.md) owns proposed comparisons.
Backend tests do not establish Unity compilation, scene binding or visual quality.

The local `AvatarDemo` scene currently references `male1` directly and is
ignored. A shared scene will replace it after runtime loading is verified.
