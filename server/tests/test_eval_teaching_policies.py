"""Unit tests for the four-condition Avatar teaching policy evaluation harness."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from scripts.eval_teaching_policies import ALL_POLICIES, main


class EvalTeachingPoliciesTest(unittest.TestCase):
    def test_cli_help_succeeds_without_app_env(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "APP_ENV"}
        env["PYTHONUTF8"] = "1"
        proc = subprocess.run(
            [sys.executable, str(SERVER_ROOT / "scripts" / "eval_teaching_policies.py"), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("--policies", proc.stdout)
        self.assertIn("--emotion-provider", proc.stdout)

    def test_inprocess_four_condition_evaluation_and_report_exports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_json = Path(tmp_dir) / "report.json"
            out_md = Path(tmp_dir) / "report.md"
            exit_code = main([
                "--mode", "inprocess",
                "--emotion-provider", "heuristic",
                "--output-json", str(out_json),
                "--output-md", str(out_md),
            ])
            self.assertEqual(exit_code, 0)
            self.assertTrue(out_json.is_file())
            self.assertTrue(out_md.is_file())

            report = json.loads(out_json.read_text(encoding="utf-8"))
            markdown = out_md.read_text(encoding="utf-8")
            by_policy = {row["policy"]: row for row in report["conditions"]}
            self.assertEqual(tuple(by_policy), ALL_POLICIES)

            for policy in ALL_POLICIES:
                row = by_policy[policy]
                self.assertEqual(row["turns"], 24)
                self.assertEqual(row["json_compliance_rate"], 1.0)
                self.assertEqual(row["total_input_tokens"], 24 * 42)
                self.assertEqual(row["total_output_tokens"], 24 * 20)
                self.assertIn(f"`{policy}`", markdown)

            neutral, rule_based, joint_llm, adaptive = (
                by_policy["neutral"], by_policy["rule_based"], by_policy["joint_llm"], by_policy["adaptive"],
            )
            self.assertEqual(adaptive["safe_expression_rate"], 1.0)
            self.assertGreater(adaptive["safe_expression_rate"], joint_llm["safe_expression_rate"])
            self.assertGreater(adaptive["affective_alignment_rate"], neutral["affective_alignment_rate"])
            self.assertGreater(adaptive["affective_alignment_rate"], joint_llm["affective_alignment_rate"])
            self.assertGreater(adaptive["affective_alignment_rate"], rule_based["affective_alignment_rate"])
            self.assertGreater(adaptive["affective_diversity"], 1)

            for non_adaptive in (neutral, rule_based, joint_llm):
                self.assertIsNone(non_adaptive["emotion_p50_ms"])
                self.assertIsNone(non_adaptive["emotion_p95_ms"])
            self.assertIsNotNone(adaptive["emotion_p50_ms"])
            self.assertIsNotNone(adaptive["emotion_p95_ms"])
            self.assertTrue(all(rec["affective_intent"] for rec in adaptive["records"]))
            self.assertIn("Est. Cost (USD)", markdown)


if __name__ == "__main__":
    unittest.main()
