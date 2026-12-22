"""End-to-end Avatar kana teaching demo script (offline in-process or live server)."""

import argparse
import asyncio
import json
import os
import sys
import tempfile
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path
from time import perf_counter
from typing import Any
from urllib.parse import quote

import httpx

# 固定 4 轮英文五十音验收对话：(用户消息, 离线替身回复, 离线替身 avatar；第 4 轮故意触发降级)。
SCRIPTED_TURNS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("Start hiragana vowels", "Welcome! Hiragana vowels are あ (a), い (i), う (u), え (e), お (o). How is あ pronounced?", {"expression": "relaxed", "action": "idle", "intensity": 0.3, "duration_ms": 1200}),
    ("Is あ pronounced a?", "That's right! あ is 'a'. Next, which vowel is い?", {"expression": "happy", "action": "nod", "intensity": 0.45, "duration_ms": 800}),
    ("I think い is u", "Close try! い is 'i' and う is 'u'. Want a hint for う?", {"expression": "neutral", "action": "nod", "intensity": 0.25, "duration_ms": 600}),
    ("Give me a hint for う", "Hint for う (u): picture an ear leaning forward while saying 'oo'. Can you type う?", {"expression": "ecstatic", "action": "jump", "intensity": 9.9, "duration_ms": -5}),
)
DEFAULT_TURNS: tuple[str, ...] = tuple(item[0] for item in SCRIPTED_TURNS)


def _expect_json(response: httpx.Response, expected: tuple[int, ...] = (200,)) -> dict[str, Any]:
    """Validate HTTP status and return parsed JSON without echoing raw secrets."""
    if response.status_code in expected:
        return response.json()
    try:
        body = response.json()
        detail = body["detail"] if isinstance(body, dict) and isinstance(body.get("detail"), str) else response.reason_phrase
    except ValueError:
        detail = response.reason_phrase
    raise RuntimeError(f"HTTP {response.status_code} on {response.request.url.path}: {detail}")


async def _setup_session(
    client: httpx.AsyncClient, headers: dict[str, str], client_id: str,
    course_id: str | None, lesson_id: str | None, policy: str = "joint_llm",
) -> tuple[str, str, str, str]:
    """Idempotently ensure workspace and Native Agent, then bind a fresh teaching Session."""
    ws = await client.get(f"/api/v1/workspaces/{quote(client_id, safe='')}")
    _expect_json(await client.post("/api/v1/workspaces", json={"username": client_id}), (200, 201)) if ws.status_code == 404 else _expect_json(ws)
    # 优先复用同名 Native Agent，避免重复运行 live 演示时触发 409 名称冲突。
    agents = _expect_json(await client.get("/api/v1/agents", headers=headers))["agents"]
    agent = next((item for item in agents if item["name"] == "Kana Demo Teacher"), None)
    if agent is not None and agent["runtime"] != "native":
        raise RuntimeError(f"Agent 'Kana Demo Teacher' uses runtime '{agent['runtime']}', expected 'native'")
    agent_id = agent["id"] if agent is not None else _expect_json(
        await client.post("/api/v1/agents", headers=headers, json={"name": "Kana Demo Teacher", "system_prompt": "Teach Japanese kana clearly in English.", "runtime": "native"}), (200, 201),
    )["id"]
    session = _expect_json(await client.post("/api/v1/sessions", headers=headers, json={"agent_id": agent_id, "title": "Gojuon Demo"}), (200, 201))
    if not _expect_json(await client.get("/api/v1/avatar/courses", headers=headers))["courses"]:
        raise RuntimeError("No teaching courses are available on the server")
    # 始终显式传入 expression_policy，缺省课程/课节留空由服务端使用默认元音课节。
    selection = {"expression_policy": policy, **{key: val for key, val in (("course_id", course_id), ("lesson_id", lesson_id)) if val}}
    binding = _expect_json(await client.put(f"/api/v1/avatar/sessions/{session['id']}/teaching", headers=headers, json=selection))
    return session["id"], binding["course_id"], binding["lesson_id"], binding["expression_policy"]


async def _run_pipeline(
    client: httpx.AsyncClient, *, mode: str, client_id: str, messages: Sequence[str],
    course_id: str | None, lesson_id: str | None, policy: str = "joint_llm",
    llm_calls: Callable[[], int] | None = None,
) -> dict[str, Any]:
    """Execute setup, multi-turn teaching chat, presentation/usage checks and preview."""
    scoped_id = client_id.strip().lower()
    if not scoped_id:
        raise ValueError("client_id must not be blank")
    headers = {"X-Client-ID": scoped_id}
    session_id, bound_course, bound_lesson, bound_policy = await _setup_session(client, headers, scoped_id, course_id, lesson_id, policy)
    turns: list[dict[str, Any]] = []
    for index, prompt in enumerate(messages, start=1):
        started = perf_counter()
        chat = _expect_json(await client.post("/api/v1/avatar/chat", headers=headers, json={"session_id": session_id, "message": prompt}))
        elapsed_ms, run_id = max(0, int((perf_counter() - started) * 1000)), chat["run_id"]
        pres = _expect_json(await client.get(f"/api/v1/avatar/runs/{run_id}/presentation", headers=headers))
        if (pres["avatar"], pres["fallback_reason"], pres["expression_policy"], pres["policy_reason"], pres["emotion_label"], pres["affective_intent"]) != (
            chat["avatar"], chat["fallback_reason"], chat["expression_policy"], chat["policy_reason"], chat["emotion_label"], chat["affective_intent"],
        ):
            raise RuntimeError(f"Presentation mismatch for run {run_id}")
        runs = _expect_json(await client.get("/api/v1/usage/runs?limit=50", headers=headers))["runs"]
        usage = next((row for row in runs if row["id"] == run_id), None)
        if usage is None:
            raise RuntimeError(f"Usage record missing for run {run_id}")
        in_tok, out_tok = usage.get("input_tokens"), usage.get("output_tokens")
        turns.append({
            "turn": index, "prompt": prompt, "run_id": run_id, "command_id": pres["command_id"], "reply": chat["reply"], "avatar": chat["avatar"],
            "fallback_reason": chat["fallback_reason"], "expression_policy": chat["expression_policy"], "policy_reason": chat["policy_reason"],
            "emotion_label": chat.get("emotion_label"), "affective_intent": chat.get("affective_intent"),
            "elapsed_ms": elapsed_ms, "input_tokens": in_tok, "output_tokens": out_tok,
            "usage_status": "reported" if (in_tok is not None or out_tok is not None) else "unavailable",
        })
    final_state = _expect_json(await client.get(f"/api/v1/avatar/sessions/{session_id}/teaching", headers=headers))
    progress = {
        "stage": final_state["current_stage"], "item_index": final_state["current_item_index"],
        "consecutive_errors": final_state["consecutive_errors"], "lesson_completed": final_state["lesson_completed"],
    }
    # 末尾执行无副作用预览，核对控制载荷与 expires_at 契约。
    preview_req = {"schema_version": 1, "avatar": {"expression": "happy", "action": "nod", "intensity": 0.4, "duration_ms": 800}}
    preview = _expect_json(await client.post("/api/v1/avatar/preview", headers=headers, json=preview_req))
    return {"mode": mode, "policy": bound_policy, "client_id": scoped_id, "course_id": bound_course, "lesson_id": bound_lesson, "session_id": session_id, "turns": turns, "progress": progress, "preview": preview, "llm_calls": llm_calls() if llm_calls else None}


async def run_demo(
    *, mode: str = "inprocess", base_url: str = "http://127.0.0.1:8000",
    client_id: str = "teaching-demo", messages: Sequence[str] = DEFAULT_TURNS,
    course_id: str | None = None, lesson_id: str | None = None, policy: str = "joint_llm",
    timeout_seconds: float = 60.0,
) -> dict[str, Any]:
    """Run the end-to-end teaching demo either in-process (offline) or against a live server."""
    if mode == "live":
        async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout_seconds) as client:
            return await _run_pipeline(client, mode="live", client_id=client_id, messages=messages, course_id=course_id, lesson_id=lesson_id, policy=policy)
    # 延迟导入 app.main，避免 --help 或 --mode live 在未设 APP_ENV 时触发默认应用初始化。
    server_root = str(Path(__file__).resolve().parents[1])
    if server_root not in sys.path:
        sys.path.insert(0, server_root)
    os.environ.setdefault("APP_ENV", "debug")
    from app.adapters.agent import NativeAgentRuntime
    from app.adapters.llm import LLMClient, LLMRequest, LLMResult, LLMStreamChunk, LLMUsage
    from app.core.database import Base
    from app.core.settings import load_settings
    from app.main import create_app
    from app.schemas.llm import LLMProvider
    from app.services.runtime_registry import RuntimeRegistry

    class _ScriptedDemoLLM(LLMClient):
        def __init__(self) -> None:
            self.call_count = 0

        async def generate(self, request: LLMRequest) -> LLMResult:
            raise AssertionError("Teaching demo must not trigger a second LLM generate() call")

        async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
            _, reply, avatar = SCRIPTED_TURNS[min(self.call_count, len(SCRIPTED_TURNS) - 1)]
            self.call_count += 1
            yield LLMStreamChunk(json.dumps({"schema_version": 1, "reply": reply, "avatar": avatar}, ensure_ascii=False), LLMProvider.MOCK, "demo-scripted", usage=LLMUsage(36, 18))

    with tempfile.TemporaryDirectory() as tmp_dir:
        base = load_settings("debug")
        settings = base.model_copy(update={"database": base.database.model_copy(update={"url": f"sqlite+aiosqlite:///{Path(tmp_dir) / 'demo_teaching.db'}"})})
        demo_app, llm, registry = create_app(settings), _ScriptedDemoLLM(), RuntimeRegistry()
        registry.register("native", lambda: NativeAgentRuntime(llm))
        demo_app.state.runtime_registry = registry
        try:
            async with demo_app.state.database.engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=demo_app), base_url="http://inprocess.local") as client:
                return await _run_pipeline(client, mode="inprocess", client_id=client_id, messages=messages, course_id=course_id, lesson_id=lesson_id, policy=policy, llm_calls=lambda: llm.call_count)
        finally:
            # Windows 上退出临时目录前释放 HTTP 与 SQLite 句柄，避免 WinError 32 或连接残留。
            if getattr(demo_app.state, "google_api_client", None) is not None:
                await demo_app.state.google_api_client.close()
            await demo_app.state.database.dispose()


def format_report(report: dict[str, Any]) -> str:
    """Render a UTF-8 safe summary without exposing credentials or raw model JSON."""
    lines = [f"=== Avatar Teaching Demo ({report['mode']}) ===", f"client_id={report['client_id']} session_id={report['session_id']} course={report['course_id']}/{report['lesson_id']} policy={report['policy']}"]
    for item in report["turns"]:
        av = item["avatar"]
        affect = f" affect={item['affective_intent']}({item['emotion_label'] or 'none'})" if item.get("affective_intent") else ""
        lines.append(f"\n[Turn {item['turn']}] user: {item['prompt']}\n  reply: {item['reply']}\n  avatar: {av['expression']}/{av['action']} intensity={av['intensity']} duration_ms={av['duration_ms']} policy={item['expression_policy']} reason={item['policy_reason'] or 'none'}{affect} fallback={item['fallback_reason'] or 'none'} command_id={item['command_id']}\n  metrics: elapsed_ms={item['elapsed_ms']} usage={item['usage_status']} tokens={item['input_tokens']}/{item['output_tokens']}")
    pv, pg = report["preview"], report["progress"]
    calls = f" llm_calls={report['llm_calls']}" if report["llm_calls"] is not None else ""
    lines.append(f"\n[Progress] stage={pg['stage']} item_index={pg['item_index']} consecutive_errors={pg['consecutive_errors']} lesson_completed={pg['lesson_completed']}\n[Preview] command_id={pv['command_id']} avatar={pv['avatar']['expression']}/{pv['avatar']['action']} policy={pv['expired_action_policy']} expires_at={pv['expires_at']}\nSummary: turns={len(report['turns'])}{calls} status=OK")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for offline in-process or live server teaching verification."""
    # 兼容 Windows PowerShell 编码，确保假名字符（あ/い/う）输出不乱码。
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("inprocess", "live"), default="inprocess")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--client-id", default="teaching-demo")
    parser.add_argument("--course-id")
    parser.add_argument("--lesson-id")
    parser.add_argument("--policy", choices=("joint_llm", "neutral", "rule_based", "adaptive"), default="joint_llm")
    parser.add_argument("--message", action="append", dest="messages")
    args = parser.parse_args(argv)
    try:
        print(format_report(asyncio.run(run_demo(mode=args.mode, base_url=args.base_url, client_id=args.client_id, messages=tuple(args.messages) if args.messages else DEFAULT_TURNS, course_id=args.course_id, lesson_id=args.lesson_id, policy=args.policy))))
        return 0
    except Exception as error:
        print(f"Teaching demo failed ({type(error).__name__}): {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
