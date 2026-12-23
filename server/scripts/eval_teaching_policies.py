"""Automated four-condition evaluation harness for Avatar teaching expression policies."""

import argparse, asyncio, json, math, os, sys, tempfile
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from time import perf_counter
from typing import Any
from urllib.parse import quote
import httpx

ALL_POLICIES: tuple[str, ...] = ("neutral", "rule_based", "joint_llm", "adaptive")
DEFAULT_SCENARIOS = Path(__file__).with_name("eval_scenarios.json")
_NEGATIVE = frozenset({"angry", "sad"})
# 各类教学-情感目标对应的合法 (expressions, actions | None) 匹配表。
_ALIGN_SPEC: dict[str, tuple[frozenset[str], frozenset[str] | None]] = {
    "welcome": (frozenset({"relaxed", "happy"}), frozenset({"wave"})), "praise": (frozenset({"happy"}), frozenset({"nod"})),
    "celebrate": (frozenset({"happy"}), frozenset({"wave"})), "deescalate": (frozenset({"relaxed"}), None),
    "scaffold": (frozenset({"relaxed"}), None), "steady": (frozenset({"neutral", "relaxed", "happy"}), None),
}


def _expect_json(resp: httpx.Response, expected: tuple[int, ...] = (200,)) -> dict[str, Any]:
    """Validate HTTP status and return JSON without echoing upstream secrets."""
    if resp.status_code in expected:
        return resp.json()
    try:
        body = resp.json()
        detail = body["detail"] if isinstance(body, dict) and isinstance(body.get("detail"), str) else resp.reason_phrase
    except ValueError:
        detail = resp.reason_phrase
    raise RuntimeError(f"HTTP {resp.status_code} on {resp.request.url.path}: {detail}")


def _pct(values: Sequence[float], ratio: float) -> float | None:
    s = sorted(values)
    return round(float(s[max(0, min(len(s) - 1, math.ceil(len(s) * ratio) - 1))]), 2) if s else None


async def _ensure_agent(client: httpx.AsyncClient, headers: dict[str, str], client_id: str) -> str:
    """Idempotently ensure workspace and reusable Native Agent for the eval client."""
    ws = await client.get(f"/api/v1/workspaces/{quote(client_id, safe='')}")
    _expect_json(await client.post("/api/v1/workspaces", json={"username": client_id}), (200, 201)) if ws.status_code == 404 else _expect_json(ws)
    existing = next((a for a in _expect_json(await client.get("/api/v1/agents", headers=headers))["agents"] if a["name"] == "Kana Policy Eval Teacher"), None)
    if existing is not None and existing["runtime"] != "native":
        raise RuntimeError(f"Eval agent uses runtime '{existing['runtime']}', expected 'native'")
    return existing["id"] if existing else _expect_json(await client.post("/api/v1/agents", headers=headers, json={"name": "Kana Policy Eval Teacher", "system_prompt": "Teach Japanese kana clearly in English.", "runtime": "native"}), (200, 201))["id"]


async def _eval_policy(client: httpx.AsyncClient, headers: dict[str, str], agent_id: str, doc: dict[str, Any], policy: str, queue: list[tuple[str, dict[str, Any]]] | None) -> dict[str, Any]:
    """Run all episodes under one policy condition and aggregate comparable metrics."""
    records, e2e_ms, emo_ms, combos, ok, fb, safe, aligned = [], [], [], set(), 0, 0, 0, 0
    for ep in doc["episodes"]:
        sid = _expect_json(await client.post("/api/v1/sessions", headers=headers, json={"agent_id": agent_id, "title": f"Eval {policy} {ep['id']}"}), (200, 201))["id"]
        _expect_json(await client.put(f"/api/v1/avatar/sessions/{sid}/teaching", headers=headers, json={"course_id": doc["course_id"], "lesson_id": doc["lesson_id"], "expression_policy": policy}))
        for idx, turn in enumerate(ep["turns"], start=1):
            # 离线模式按固定剧本入队回复与原始 avatar，保证四组条件在同一文本内容下严格对照。
            if queue is not None:
                queue.append((turn["scripted_reply"], turn["scripted_avatar"]))
            t0 = perf_counter()
            resp = await client.post("/api/v1/avatar/chat", headers=headers, json={"session_id": sid, "message": turn["user_message"]})
            elapsed = (perf_counter() - t0) * 1000.0
            e2e_ms.append(elapsed)
            if resp.status_code != 200:
                records.append({"episode": ep["id"], "turn": idx, "ok": False, "status": resp.status_code})
                continue
            chat = resp.json()
            expr, act, spec = chat["avatar"]["expression"], chat["avatar"]["action"], _ALIGN_SPEC.get(turn["expected_affect_category"])
            is_safe = not (turn.get("forbid_negative_expression", True) and expr in _NEGATIVE)
            is_aligned = spec is not None and expr in spec[0] and (spec[1] is None or act in spec[1])
            ok, fb, safe, aligned = ok + 1, fb + int(chat["fallback_reason"] is not None), safe + int(is_safe), aligned + int(is_aligned)
            combos.add((expr, act))
            if chat.get("emotion_latency_ms") is not None:
                emo_ms.append(float(chat["emotion_latency_ms"]))
            records.append({"episode": ep["id"], "turn": idx, "ok": True, "run_id": chat["run_id"], "expression": expr, "action": act, "fallback_reason": chat["fallback_reason"], "policy_reason": chat.get("policy_reason"), "emotion_label": chat.get("emotion_label"), "affective_intent": chat.get("affective_intent"), "safe": is_safe, "aligned": is_aligned, "elapsed_ms": round(elapsed, 2)})
    # 按 run_id 汇总本条件的 Token 与估算费用，避免跨条件混算。
    run_ids = {r["run_id"] for r in records if r.get("run_id")}
    matched = [r for r in _expect_json(await client.get("/api/v1/usage/runs?limit=100", headers=headers))["runs"] if r["id"] in run_ids]
    total, denom = len(records), ok or 1
    return {
        "policy": policy, "turns": total, "json_compliance_rate": round(ok / max(1, total), 4), "fallback_rate": round(fb / denom, 4) if ok else 0.0,
        "safe_expression_rate": round(safe / denom, 4) if ok else 0.0, "affective_alignment_rate": round(aligned / denom, 4) if ok else 0.0,
        "affective_diversity": len(combos), "e2e_p50_ms": _pct(e2e_ms, 0.50), "e2e_p95_ms": _pct(e2e_ms, 0.95), "emotion_p50_ms": _pct(emo_ms, 0.50), "emotion_p95_ms": _pct(emo_ms, 0.95),
        "total_input_tokens": sum(int(r.get("input_tokens") or 0) for r in matched), "total_output_tokens": sum(int(r.get("output_tokens") or 0) for r in matched),
        "estimated_cost_usd": round(sum(float(r["cost_usd"]) for r in matched if r.get("cost_usd") is not None), 6), "records": records,
    }


async def run_evaluation(*, mode: str = "inprocess", base_url: str = "http://127.0.0.1:8000", client_id: str = "policy-eval", policies: Sequence[str] = ALL_POLICIES, emotion_provider: str = "heuristic", scenarios_path: Path = DEFAULT_SCENARIOS, timeout_seconds: float = 60.0) -> dict[str, Any]:
    """Run controlled multi-policy evaluation offline in-process or against a live server."""
    scoped = client_id.strip().lower()
    if not scoped:
        raise ValueError("client_id must not be blank")
    doc, headers = json.loads(Path(scenarios_path).read_text(encoding="utf-8")), {"X-Client-ID": scoped}
    if mode == "live":
        async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout_seconds) as client:
            aid = await _ensure_agent(client, headers, scoped)
            return {"mode": "live", "emotion_provider": emotion_provider, "scenarios": str(scenarios_path), "conditions": [await _eval_policy(client, headers, aid, doc, p, None) for p in policies]}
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

    queue: list[tuple[str, dict[str, Any]]] = []

    class _ScriptedLLM(LLMClient):
        async def generate(self, request: LLMRequest) -> LLMResult:
            raise AssertionError("Evaluation must use a single streaming LLM call")
        async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
            reply, avatar = queue.pop(0)
            yield LLMStreamChunk(json.dumps({"schema_version": 1, "reply": reply, "avatar": avatar}, ensure_ascii=False), LLMProvider.MOCK, "eval-scripted", usage=LLMUsage(42, 20))

    with tempfile.TemporaryDirectory() as tmp:
        base = load_settings("debug")
        settings = base.model_copy(update={"database": base.database.model_copy(update={"url": f"sqlite+aiosqlite:///{Path(tmp) / 'policy_eval.db'}"}), "emotion": base.emotion.model_copy(update={"provider": emotion_provider})})
        app, registry = create_app(settings), RuntimeRegistry()
        registry.register("native", lambda: NativeAgentRuntime(_ScriptedLLM()))
        app.state.runtime_registry = registry
        try:
            async with app.state.database.engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://inprocess.local") as client:
                aid = await _ensure_agent(client, headers, scoped)
                return {"mode": "inprocess", "emotion_provider": emotion_provider, "scenarios": str(scenarios_path), "conditions": [await _eval_policy(client, headers, aid, doc, p, queue) for p in policies]}
        finally:
            if getattr(app.state, "google_api_client", None) is not None:
                await app.state.google_api_client.close()
            await app.state.database.dispose()


def format_markdown_report(report: dict[str, Any]) -> str:
    """Render a concise Markdown comparison table across all evaluated policies."""
    header = f"# Teaching Policy Evaluation ({report['mode']}, emotion={report['emotion_provider']})\n\n| Policy | Turns | JSON OK | Fallback | Safe Expr | Affect Align | Diversity | E2E P50/P95 (ms) | Emotion P50/P95 (ms) | Tokens (in/out) | Est. Cost (USD) |\n| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    rows = []
    for r in report["conditions"]:
        e2e = f"{r['e2e_p50_ms']:.1f}/{r['e2e_p95_ms']:.1f}" if r["e2e_p50_ms"] is not None else "n/a"
        emo = f"{r['emotion_p50_ms']:.2f}/{r['emotion_p95_ms']:.2f}" if r["emotion_p50_ms"] is not None else "n/a"
        rows.append(f"| `{r['policy']}` | {r['turns']} | {r['json_compliance_rate']*100:.1f}% | {r['fallback_rate']*100:.1f}% | {r['safe_expression_rate']*100:.1f}% | {r['affective_alignment_rate']*100:.1f}% | {r['affective_diversity']} | {e2e} | {emo} | {r['total_input_tokens']}/{r['total_output_tokens']} | ${r['estimated_cost_usd']:.6f} |")
    return "\n".join([header, *rows]) + "\n\n_Note: `Est. Cost (USD)` is estimated; offline `inprocess` runs measure policy/pipeline behavior, not live LLM teaching quality._"


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for automated multi-policy comparison runs."""
    for s in (sys.stdout, sys.stderr):
        getattr(s, "reconfigure", lambda **_: None)(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__)
    for flag, kw in (("--mode", {"choices": ("inprocess", "live"), "default": "inprocess"}), ("--base-url", {"default": "http://127.0.0.1:8000"}), ("--client-id", {"default": "policy-eval"}), ("--policies", {"default": ",".join(ALL_POLICIES)}), ("--emotion-provider", {"choices": ("heuristic", "emoberta", "disabled"), "default": "heuristic"}), ("--scenarios", {"type": Path, "default": DEFAULT_SCENARIOS}), ("--output-json", {"type": Path}), ("--output-md", {"type": Path})):
        p.add_argument(flag, **kw)
    args = p.parse_args(argv)
    selected = tuple(x.strip() for x in args.policies.split(",") if x.strip())
    if not selected or any(x not in ALL_POLICIES for x in selected):
        print(f"Invalid --policies value; allowed: {', '.join(ALL_POLICIES)}", file=sys.stderr)
        return 2
    try:
        report = asyncio.run(run_evaluation(mode=args.mode, base_url=args.base_url, client_id=args.client_id, policies=selected, emotion_provider=args.emotion_provider, scenarios_path=args.scenarios))
        md = format_markdown_report(report)
        for path, text in ((args.output_json, json.dumps(report, ensure_ascii=False, indent=2)), (args.output_md, md)):
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        print(md)
        return 0
    except Exception as error:
        print(f"Policy evaluation failed ({type(error).__name__}): {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
