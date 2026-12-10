"""Smoke tests for the offline end-to-end Avatar teaching demo script."""

import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scripts.demo_teaching import DEFAULT_TURNS, format_report, main, run_demo


class DemoTeachingScriptTest(unittest.IsolatedAsyncioTestCase):
    async def test_inprocess_demo_completes_four_turns_fallback_usage_and_preview(self) -> None:
        report = await run_demo(mode="inprocess", client_id="Demo-Client")

        self.assertEqual(report["mode"], "inprocess")
        self.assertEqual(report["client_id"], "demo-client")
        self.assertEqual((report["course_id"], report["lesson_id"]), ("gojuon-en", "hiragana-vowels"))
        self.assertEqual(report["llm_calls"], len(DEFAULT_TURNS))

        turns = report["turns"]
        self.assertEqual(len(turns), 4)
        self.assertEqual([item["prompt"] for item in turns], list(DEFAULT_TURNS))

        # 前 3 轮为合法教学表情/动作，第 4 轮验证非法 avatar 保留纯文本 reply 并安全降级。
        self.assertIsNone(turns[0]["fallback_reason"])
        self.assertEqual(turns[1]["avatar"]["expression"], "happy")
        self.assertEqual(turns[1]["avatar"]["action"], "nod")
        self.assertIsNone(turns[1]["fallback_reason"])

        fallback_turn = turns[3]
        self.assertIn("う", fallback_turn["reply"])
        self.assertNotIn("schema_version", fallback_turn["reply"])
        self.assertEqual(
            fallback_turn["avatar"],
            {"expression": "neutral", "action": "idle", "intensity": 0.0, "duration_ms": 0},
        )
        self.assertEqual(fallback_turn["fallback_reason"], "invalid_avatar")

        for item in turns:
            self.assertEqual(item["command_id"], f"avatar:{item['run_id']}")
            self.assertEqual(item["usage_status"], "reported")
            self.assertEqual((item["input_tokens"], item["output_tokens"]), (36, 18))

        preview = report["preview"]
        self.assertEqual(preview["schema_version"], 1)
        self.assertTrue(str(preview["command_id"]).startswith("preview:"))
        self.assertEqual(preview["avatar"]["expression"], "happy")
        self.assertEqual(preview["avatar"]["action"], "nod")
        self.assertIsNone(preview["fallback_reason"])
        self.assertEqual(preview["expired_action_policy"], "drop")

        rendered = format_report(report)
        self.assertIn("あ", rendered)
        self.assertIn("fallback=invalid_avatar", rendered)
        self.assertIn("status=OK", rendered)


class DemoTeachingCLITest(unittest.TestCase):
    def test_cli_help_succeeds_without_app_env(self) -> None:
        env = {key: value for key, value in os.environ.items() if key != "APP_ENV"}
        script_path = Path(__file__).resolve().parents[1] / "scripts" / "demo_teaching.py"
        result = subprocess.run(
            [sys.executable, str(script_path), "--help"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("--mode", result.stdout)
        self.assertIn("--base-url", result.stdout)

    def test_cli_inprocess_returns_zero_and_prints_summary(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["--mode", "inprocess", "--client-id", "cli-demo"])
        self.assertEqual(code, 0)
        output = buffer.getvalue()
        self.assertIn("=== Avatar Teaching Demo (inprocess) ===", output)
        self.assertIn("Summary: turns=4 llm_calls=4 status=OK", output)
