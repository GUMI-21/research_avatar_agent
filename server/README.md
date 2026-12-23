# Server

This directory contains the backend service for the personal AI workspace and
emotion-aware avatar assistant.

FastAPI owns REST/WebSocket APIs, client-scoped persistence, Native Agent runs,
memory, tools, MCP, Google OAuth connections, usage and Markdown retrieval.
Native tool calling is wired through OpenAI, Gemini, and DeepSeek adapters;
Mock is a deterministic echo for tests and cannot select tools. Provider tool
requests are covered by adapter tests, but live-account end-to-end validation
remains outstanding.
LangGraph coordinates manual/automatic handoff with an in-memory checkpointer;
pending tool approvals are also in memory. Event replay does not provide
cross-process execution recovery. Codex runs use an optional CLI proxy adapter.

Google token refresh, Gmail/Calendar tools and Agent Skills are implemented;
real-account integration and demo failure-path validation remain.
See the [workspace roadmap](../docs/zh/internship_agent_workspace_plan.md) for
the current baseline and the [tool plan](../docs/zh/tool_mcp_skill_plan.md) for
acceptance criteria. This README owns environment and validation commands.

## Avatar teaching backend

The active Avatar scope is English-led Japanese kana teaching. Project-root
`courses/gojuon-en/SKILL.md` provides the initial lesson script. The first batch
adds CourseSelection, TeachingTurn and validated AvatarControl contracts plus
optional speech/independent-emotion ports. CourseCatalog now discovers/validates
courses separately during app creation. Teaching Session storage and its Repository
now exist, alongside course listing and initial binding REST. Internal request
preparation, enforced permissions and joint-output parsing are wired into WebSocket
Runs for bound Sessions. Unbound Sessions retain normal Workspace behavior.
HTTP teaching chat uses the same chain and guard. Successful teaching Runs commit
their replies, presentations and turn progress together. The legacy Unity API remains unchanged.

Teaching supports four expression policy conditions (`neutral`, `rule_based`, `joint_llm`,
and `adaptive`) over editable per-lesson templates in `courses/gojuon-en/SKILL.md`.
Non-`adaptive` policies make zero independent emotion calls; `adaptive` invokes the
configured `EmotionAnalyzer` (`heuristic` deterministic baseline by default, `disabled`,
or optional lazy-loaded local `emoberta`) and persists auditable emotion/intent columns
on `teaching_presentations` without adding a second LLM call. The current Skills
configuration does not automatically load `courses/`. See the
[Avatar backend plan](../docs/zh/avatar_integration_plan.md) for implemented scope,
subsequent phases and acceptance boundaries.

### Course discovery configuration

`courses.directories` defaults to the repository's `courses/` directory independently
of `skills.directories`; `courses.max_file_bytes` defaults to 65536. The tracked
template uses `../courses`, relative to the Server working directory. Custom
relative paths follow the same working-directory rule. Existing local YAML needs
no update to use the absolute default. Set `directories: []` to disable discovery;
missing directories produce an empty catalog.

Declare `metadata.lesson_ids` with matching unindented level-two Markdown
headings outside code fences. Discovery validates en/ja languages, uniqueness,
IDs, file size, UTF-8, YAML and resolved paths. Invalid files raise CourseCatalogError
and prevent app creation; an explicit refresh on an existing catalog retains
its prior snapshot on failure. Refresh currently has no public API and is not
an automatic watcher. Logs record counts/error types, not script content.

### Teaching Session storage

Apply Alembic migrations using the commands below before startup. The
`teaching_session_states` table holds one binding per conversation: client scope,
course/lesson IDs, script SHA256, `completed_turns=0` and `state_version=1`.
The turn count does not measure mastery. Repository creation/lookup enforce client
scope and only flush; the caller owns commit/rollback. Creation logs are marked
`db_mutation_staged`, not committed. Script bodies are not archived in this table.
Service validates catalog selection and Native ownership, commits/rolls back, and
logs successful binds as `db_mutation_committed`. Rebinding remains deferred.
Successful Runs compare the state version used at generation time and increment
`completed_turns` and `state_version` by one.

### Teaching resource APIs

All require the temporary `X-Client-ID` header (data scope, not authentication).

- `GET /api/v1/avatar/courses`: shared public course metadata, lesson IDs and hashes;
  no script bodies, internal metadata or server paths.
- `GET /api/v1/avatar/sessions/{session_id}/teaching`: the client's stored configuration.
- `PUT /api/v1/avatar/sessions/{session_id}/teaching`: initial binding using
  `{"course_id":"gojuon-en","lesson_id":"hiragana-vowels"}`; `{}` selects these defaults.

Only the client's own Native Session can bind a real course/lesson. The server
sets the script hash, counters and version; responses use UTC timestamps.
Identical retries preserve progress/version/timestamps. Changing lesson or script
hash returns 409 pending lesson-switching and script migration rules. Concurrent
insert conflicts return 409 and may be retried. Missing/cross-client resources
and unavailable courses/lessons return 404; non-Native binding returns 409 and
invalid inputs 422. Stored configuration remains readable after catalog removal,
but PUT still validates the catalog; no archived-script execution is provided.
These endpoints do not call an LLM, create a Run or advance progress.

### Internal teaching preparation

`TeachingService.prepare(RuntimeRequest)` rechecks client-scoped binding/Session,
the bound Native Agent and the current course/lesson/hash. It rejects target
overrides, missing/changed scripts and course context over 8,000 characters rather
than truncate scripts. The course section includes the complete body, selected
lesson, hash, state version and committed-turn count (not mastery). This is not
a total request token limit. Existing dialogue/memory/RAG/model fields are preserved;
their assembly remains responsible for scoping and budgets.

The returned internal request uses `mode="teaching"`; Native disables all tools,
rejects unsolicited calls and keeps teaching instructions for greetings. LangGraph
also blocks manual/automatic handoff. `mode="workspace"` remains the default.
Preparation makes no model call or database mutation; RunExecutionService now uses
it before creating teaching Runs/user Messages. Tests are not live-model teaching validation.

### Internal teaching output parsing

Native teaching mode buffers up to 65,536 raw output characters including JSON
escaping/whitespace. `TeachingTurnParser` validates one JSON object and its
version/top-level fields/nonblank reply before validating avatar. Invalid avatar
alone preserves reply and replaces the whole control with neutral/idle and zero
intensity/duration (`invalid_avatar`); absent/partial avatar uses contract defaults.
Bad JSON, duplicate keys, nonstandard NaN/Infinity, unknown top-level fields,
invalid replies/versions and Markdown wrappers fail rather than produce a fabricated reply.

Only validated reply becomes one `assistant_delta`. `run_finished.payload.teaching`
contains schema version, validated avatar and fallback reason, not an executable
Unity command. Successful Runs also store the validated metadata in
`teaching_presentations`, keyed by `run_id` with the course, lesson and script version.
Failures discard buffered output; received Provider Usage
is retained when available, without a retry/second model call. Error/fallback
metadata excludes raw JSON/invalid controls. Ordinary Workspace streaming is unchanged.

### Teaching over WebSocket

After binding, use the existing `/api/v1/ws?client_id=...` send_message command
with `session_id` and `content`. Teaching mode is selected server-side, not a client
flag. Course/Native/hash checks happen before Run/Message creation; teaching excludes
other Agents and Workspace Agent Skills while retaining recent messages/memory/RAG.
On success, one transaction commits the plain assistant reply, presentation,
turn progress, completed Run status and terminal event before the terminal frame
is sent. The assistant delta remains ephemeral. User Messages and received Usage
remain available if the success transaction fails.

An app-scoped `SessionRunGuard` claims `(client_id, session_id)` for all WS Runs and
binding PUTs. Busy requests are rejected, not queued: cross-connection `session_busy`,
same-connection `run_in_progress`, binding PUT 409. Bound Sessions without catalog/guard
fail closed (`teaching_conflict`); unavailable resources return `not_found`.
Binding PUT returns 503 when the shared guard is missing.
Failure/cancel/early close release ownership after iterator cleanup. Cancellation
before commit rolls back staged changes. If cancellation occurs during commit,
the database outcome determines the terminal state.
This is a single-process/event-loop guard: use one Server worker, not a distributed lock
or execution-recovery mechanism. Local cancellation does not guarantee upstream billing stops.
HTTP `/avatar/chat` reuses this service/guard; the teaching endpoint never falls back to Workspace.

### HTTP teaching chat

`POST /api/v1/avatar/chat` requires `X-Client-ID` and a bound Native Session:

```json
{"session_id":"<existing-session-id>","message":"Let's practice hiragana vowels."}
```

Only these two request fields are accepted. Whitespace is trimmed; ID/message must
be nonblank and at most 36/10,000 characters. Response fields are `schema_version`,
`session_id`, `run_id`, `reply`, `avatar`, `fallback_reason`. The server drains the
existing Run stream and returns only its completed, validated result; it does not
duplicate LLM calls or Message/Run writes. Usage remains in `/api/v1/usage/runs`,
matched by `run_id`.

Missing/unbound/cross-client resources return 404; busy/Native/version conflicts 409;
invalid input 422; unavailable dependencies/runtime 503; model configuration errors
400, timeouts 504, invalid model output/provider failures 502; internal errors 500.
Provider/model bodies are not returned in errors. HTTP and WS reject overlapping
Runs on the same scoped Session in either direction. HTTP returns one full reply,
not live status, and client disconnect is not guaranteed to cancel upstream work;
use WS for progress/cancel. Legacy `/unity/chat` is unchanged.

### Independent emotion config and four-condition evaluation

Configure the optional independent text emotion analyzer under `emotion:` in local YAML
(defaults apply when omitted):

```yaml
emotion:
  provider: heuristic          # disabled | heuristic | emoberta
  model: tae898/emoberta-base  # used lazily only when provider=emoberta
  timeout_seconds: 2.0
  max_history_turns: 4
  max_context_chars: 1200
```

`emoberta` imports `transformers` lazily on first inference and degrades safely to neutral
with an auditable fallback reason if dependencies are missing or inference times out.
Run the fixed 24-turn four-policy benchmark (`neutral` / `rule_based` / `joint_llm` / `adaptive`)
from `server/` in Windows PowerShell:

```powershell
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe scripts\eval_teaching_policies.py --mode inprocess
.\.venv\Scripts\python.exe scripts\eval_teaching_policies.py --mode inprocess --output-json runtime/eval_report.json --output-md runtime/eval_report.md
.\.venv\Scripts\python.exe scripts\eval_teaching_policies.py --mode live --base-url http://127.0.0.1:8000
```

Offline `inprocess` runs validate policy logic, safety, alignment, latency and token accounting
deterministically; live LLM teaching quality and human perceptual ratings require separate evaluation.

## Directory Layout

```text
server/
  run_avatar_server.py  environment-aware server startup entrypoint
  requirements.txt    Python runtime dependencies for local development
  config/
    config_example.yaml  tracked template for local environment configs
  docs/               concise English backend documentation
  app/
    main.py           FastAPI application entrypoint
    api/              FastAPI route layer
    core/             settings, dependency wiring, shared runtime config
    orchestration/    LangGraph run state, routing nodes, and handoff loop
    tools/            file tools, Registry, approvals and MCP transports
    schemas/          request/response and internal data contracts
    services/         application services used by routes and graph nodes
    repositories/     persistence boundaries for memory, context, and runs
    adapters/         external adapters such as LLM, avatar, and connectors
    observability/    logging, tracing, and run diagnostics
  data/
    seed/             seed project context, seed memories, and demo fixtures
  logs/               logging utility code; runtime output goes elsewhere
  scripts/            local development and demo scripts
  tests/              backend tests
```

## Logging

The template uses the Unix temporary log path below. Windows development uses
the Git-ignored `server/runtime/logs/` directory instead:

```text
/tmp/avatar_agent_log/server.log
```

The `server/logs/` directory is reserved for logging utility code such as logger
configuration helpers, formatters, file handler setup, request ID helpers, and
future LangGraph run logging integration.

Logs rotate at 10 MB, are compressed with gzip, and are retained for 30 days by
default. See the [logging document](docs/logging.md) for configuration and usage.

The public JSON protocol is documented in the [API design](docs/api.md).

## Configuration

The server loads its complete runtime configuration from `config/debug.yaml` or
`config/prod.yaml`. Both local files are ignored by Git; `config/config_example.yaml`
is the tracked template.

```bash
cp config/config_example.yaml config/debug.yaml
cp config/config_example.yaml config/prod.yaml
```

The current local files use `DEBUG` logging with reload enabled for `debug`, and
`INFO` logging with reload disabled for `prod`.

The tracked template also defines provider-independent LLM timeout and output
limits plus default models and base URLs for OpenAI, Gemini, and DeepSeek. API
keys are not stored in YAML. Set `OPENAI_API_KEY`, `GOOGLE_API_KEY` or
`GEMINI_API_KEY`, and `DEEPSEEK_API_KEY` in the server environment, or send a
key to a local runtime configuration endpoint.

## Local Startup

### Windows PowerShell

From the repository root, use Python 3.11 and the project virtual environment.
Calling its interpreter directly avoids PowerShell activation-policy changes:

```powershell
cd server
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path config/debug.yaml)) {
    Copy-Item config/config_example.yaml config/debug.yaml
}
```

In `config/debug.yaml`, set `logging.directory` to `./runtime/logs` on Windows.
Keep `database.url: sqlite+aiosqlite:///data/personal_agent.db` and the default
`mock` provider. Existing configs must also include the template's database and
embedding sections. The local YAML, database, models, and runtime logs are ignored
by Git. No cloud API key is needed for Mock chat.

```powershell
New-Item -ItemType Directory -Force data | Out-Null
$env:APP_ENV = "debug"
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe run_avatar_server.py --env debug
```

In another terminal, run `Invoke-RestMethod http://127.0.0.1:8000/ping`.
API documentation is at `http://127.0.0.1:8000/docs`. Register a lowercase local
username through `/api/v1/workspaces`, then send it as `X-Client-ID`; this is
workspace scoping rather than authentication.
Run commands from `server/` because the database path is relative to that directory.
Keep `PYTHONUTF8=1` for Windows validation: course fixtures include Japanese text,
and some existing test reads otherwise use the system's legacy encoding.
Codex Agents additionally require `codex` on `PATH` and a working Codex/CC Switch login; the server never reads or stores Codex credentials.
Set `codex.workspace_root` to the only directory tree Codex Agents may use; each Agent may select that root or one of its descendant project directories.
The web settings page reads `GET /api/v1/codex/status` once per minute to show the Server host login mode, plan, and Codex rate-limit windows without exposing account identity or credentials.
The first server startup downloads the embedding model into `data/models/fastembed`;
ordinary unit tests use substitutes and do not validate model download or quality.
The real symlink-escape test skips on Windows error 1314 when the current user
lacks symlink privileges; run it with Developer Mode or appropriate privileges
to cover that filesystem case.

Run the complete suite for each backend batch; use its actual result rather than
a fixed historical test count. OpenAI Responses supports the structured
`delegate_to_agent` tool. Gemini and DeepSeek continue to support normal streamed
chat, while their automatic handoff wire formats are deferred until after the
current tool-chain milestone.

### Playwright MCP on Windows

Install Node.js 20 or newer and make `npx.cmd` available on `PATH`. Add a
stdio server to the ignored `config/debug.yaml`; keep the domain list and
blocked tools appropriate for the machine:

```yaml
mcp:
  stdio_servers:
    - name: playwright
      command: npx.cmd
      args: [-y, "@playwright/mcp@latest", "--headless", "--isolated", "--browser=chrome", "--image-responses=omit"]
      timeout_seconds: 60
      allowed_domains: [localhost, 127.0.0.1, demo.playwright.dev]
      blocked_tools: [browser_run_code_unsafe, browser_file_upload, browser_evaluate, browser_webmcp_call]
  http_servers: []
```

Verify the real MCP handshake, tool discovery, browser launch, and navigation
from `server/`:

```powershell
.\.venv\Scripts\python.exe scripts\check_mcp.py --env debug --server playwright
.\.venv\Scripts\python.exe scripts\check_mcp.py --env debug --server playwright --navigate https://demo.playwright.dev/todomvc/
```

The URL filter protects direct `url` arguments sent through this MCP client.
It does not inspect redirects or every subresource request, so retain Playwright
network policy and host-level network restrictions for untrusted sites.
### Google OAuth on Windows

Create a Google Cloud OAuth client of type **Web application**, enable the Gmail
and Calendar APIs, and register this exact local redirect URI:

```text
http://127.0.0.1:8000/api/v1/google/oauth/callback
```

Provide application credentials only through the Server process environment:

```powershell
$env:GOOGLE_OAUTH_CLIENT_ID = "your-client-id"
$env:GOOGLE_OAUTH_CLIENT_SECRET = "your-client-secret"
$env:GOOGLE_OAUTH_REDIRECT_URI = "http://127.0.0.1:8000/api/v1/google/oauth/callback"
```

`POST /api/v1/google/oauth/start` with `X-Client-ID` returns the Google
authorization URL. Google redirects the browser to the callback, where the
Server validates one-time state and PKCE before encrypting the refresh token.
`GET /api/v1/google/oauth/status` returns only connection metadata for that
client. `DELETE /api/v1/google/oauth/connection` revokes the token at Google
before deleting the local ciphertext. The client secret and tokens must never
be added to YAML, logs, or Git.

#### Unread Gmail summary smoke test

Create a Google Cloud project, enable the Gmail API, and configure the OAuth
consent screen. For a personal Gmail test account, select an External audience
in Testing and add that account as a test user. Create an OAuth client of type
**Web application** with the exact redirect URI above. See Google's
[Gmail setup](https://developers.google.com/workspace/gmail/api/quickstart/python)
and [web-server OAuth guide](https://developers.google.com/identity/protocols/oauth2/web-server).
The current consent request includes Gmail read/compose/send and Calendar
read/events scopes; use a dedicated test account.

Start Server with the OAuth environment variables above in the same PowerShell
session. Set `$clientId` to the user ID selected in the Web settings, then run:

```powershell
$clientId = "local-demo"
$headers = @{ "X-Client-ID" = $clientId }
$auth = Invoke-RestMethod -Method Post -Headers $headers -Uri http://127.0.0.1:8000/api/v1/google/oauth/start
Start-Process $auth.authorization_url
```

Complete consent in the browser, then check status in the same terminal:

```powershell
Invoke-RestMethod -Headers $headers -Uri http://127.0.0.1:8000/api/v1/google/oauth/status
```

It should report
`connected: true`. Configure a real tool-capable Native Agent model in Web
(Mock does not select tools). Ask it to “总结当前未读邮件，并注明是否还有更多邮件”.
Approve the `external_read` request for `gmail_read_unread_messages` in the
Run. The tool reads up to eight newest unread messages without marking them
read; the answer should say when more messages or truncated bodies remain.
The callback shows a small JSON success response, and no mail body should appear
in ordinary Server logs or Run audit metadata.

### macOS / Linux

Install dependencies in a virtual environment, then start the API server from
the `server/` directory. Use the Unix interpreter path rather than the Windows
`.venv/Scripts/python.exe` path:

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
if [ ! -f config/debug.yaml ]; then
    cp config/config_example.yaml config/debug.yaml
fi
APP_ENV=debug ./.venv/bin/python -m alembic upgrade head
./.venv/bin/python -m pip check
APP_ENV=debug ./.venv/bin/python -m unittest discover -s tests -v
./.venv/bin/python run_avatar_server.py --env debug
```

The complete suite uses the default OS temporary directory; file-tool assertions
compare canonical paths, so macOS `/var` aliases do not require a TMPDIR override.
For Playwright MCP, use the Windows configuration above with `command: npx`
instead of `npx.cmd`, then run the checks with `./.venv/bin/python` and
`scripts/check_mcp.py`. Use an isolated headless profile and test pages without
private accounts. These checks validate browser transport, not model selection.

Production-mode configuration:

```bash
python run_avatar_server.py --env prod
```

Health check:

```bash
curl http://127.0.0.1:8000/ping
```

## Docker Startup

Docker is an optional alternative to the local virtual environment. Start the
server from this directory:

```bash
docker compose up --build
```

The API is available at `http://127.0.0.1:8000`. Runtime logs are stored under
`runtime/docker-logs/`, which is ignored by Git. Stop the service with:

```bash
docker compose down
```

Cloud provider keys remain optional because the default provider is `mock`.
Set them in the shell before starting Compose when needed; they are passed as
environment variables and are not copied into the image.

Chat placeholder:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/unity/chat \
  -H "Content-Type: application/json" \
  -d '{"session_id":"unity-demo","message":"Hello"}'
```

Select the active provider with its configured defaults:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/llm/config \
  -H "Content-Type: application/json" \
  -d '{"provider":"openai"}'
```

The web UI submits this configuration from the Agent create/edit dialog only;
Unity and API clients can still use the endpoint directly. Submitted provider keys are
scoped by `client_id + provider`, encrypted before SQLite persistence, and
never returned by the API. The local Fernet master key is generated at
`runtime/credential.key`; keep that ignored runtime file when retaining the
database, because losing it makes stored provider keys unreadable. Environment
variable keys remain outside the database. See the [API design](docs/api.md)
for explicit-key examples and security constraints.

Run the backend tests from the `server/` directory:

```bash
python -m unittest discover -s tests -v
```

## Deferred Avatar Workflow

The future teaching workflow below is separate from the current Workspace milestone:

```text
user_input
  -> load_project_context
  -> retrieve_memory
  -> plan_task
  -> generate_response
  -> update_emotion_state
  -> build_avatar_control
  -> return_workspace_state
```

## Documentation Policy

Research and project-level documents are maintained in both English and Chinese
under `docs/en/` and `docs/zh/`. Backend technical documents are concise English
documents under `server/docs/`.
