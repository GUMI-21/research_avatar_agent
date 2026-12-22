"""Upgrade an existing workspace without modifying its conversations."""

import tempfile
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select

from app.models import (
    AgentRecord,
    RunRecord,
    SessionRecord,
    TeachingPresentationRecord,
    TeachingSessionRecord,
)


class TeachingMigrationTest(unittest.TestCase):
    def test_upgrade_defaults_metadata_and_downgrade_preserve_conversations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "teaching.db"
            server = Path(__file__).resolve().parents[1]
            config = Config(str(server / "alembic.ini"))
            config.set_main_option("script_location", str(server / "migrations"))
            config.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{path}")
            command.upgrade(config, "20261020_22")
            engine = create_engine(f"sqlite:///{path}")
            try:
                with engine.begin() as connection:
                    connection.execute(AgentRecord.__table__.insert().values(
                        id="teacher", client_id="client-a", name="Teacher", system_prompt="Teach."
                    ))
                    connection.execute(SessionRecord.__table__.insert().values(
                        id="conversation", client_id="client-a", agent_id="teacher"
                    ))
                    connection.execute(RunRecord.__table__.insert().values(
                        id="run-legacy", client_id="client-a", session_id="conversation",
                        agent_id="teacher", runtime="native", status="completed",
                    ))
                    # Insert pre-20261215_23 rows to verify upgrade backfills server defaults safely.
                    connection.exec_driver_sql(
                        "INSERT INTO teaching_session_states "
                        "(session_id,client_id,course_id,lesson_id,course_version,created_at,updated_at) "
                        "VALUES (?,?,?,?,?,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",
                        ("conversation", "client-a", "gojuon-en", "hiragana-vowels", "a" * 64),
                    )
                    connection.exec_driver_sql(
                        "INSERT INTO teaching_presentations "
                        "(run_id,client_id,course_id,lesson_id,course_version,schema_version,avatar,fallback_reason) "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        ("run-legacy", "client-a", "gojuon-en", "hiragana-vowels", "a" * 64, 1, "{}", None),
                    )
                command.upgrade(config, "head")
                command.check(config)
                inspector = inspect(engine)
                self.assertEqual(
                    inspector.get_pk_constraint("teaching_presentations")["constrained_columns"],
                    ["run_id"],
                )
                self.assertEqual(
                    inspector.get_pk_constraint("teaching_session_states")["constrained_columns"],
                    ["session_id"],
                )
                with engine.connect() as connection:
                    row = connection.execute(select(TeachingSessionRecord.__table__)).mappings().one()
                    self.assertEqual(row["completed_turns"], 0)
                    self.assertEqual(row["state_version"], 1)
                    self.assertEqual(row["expression_policy"], "joint_llm")
                    self.assertEqual(row["current_stage"], "intro")
                    self.assertEqual(row["current_item_index"], 0)
                    self.assertEqual(row["consecutive_errors"], 0)
                    self.assertEqual(row["lesson_completed"], False)
                    presentation = connection.execute(select(TeachingPresentationRecord.__table__)).mappings().one()
                    self.assertEqual(presentation["expression_policy"], "joint_llm")
                    self.assertIsNone(presentation["policy_reason"])
                    self.assertIsNone(presentation["emotion_label"])
                    self.assertIsNone(presentation["emotion_confidence"])
                    self.assertIsNone(presentation["emotion_latency_ms"])
                    self.assertIsNone(presentation["affective_intent"])

                command.downgrade(config, "20261215_23")
                pres_23_cols = {col["name"] for col in inspect(engine).get_columns("teaching_presentations")}
                for col_name in ("emotion_label", "emotion_confidence", "emotion_latency_ms", "affective_intent"):
                    self.assertNotIn(col_name, pres_23_cols)
                self.assertIn("policy_reason", pres_23_cols)

                command.downgrade(config, "20261020_22")
                session_cols = {col["name"] for col in inspect(engine).get_columns("teaching_session_states")}
                self.assertNotIn("expression_policy", session_cols)
                self.assertNotIn("current_stage", session_cols)
                pres_cols = {col["name"] for col in inspect(engine).get_columns("teaching_presentations")}
                self.assertNotIn("policy_reason", pres_cols)

                command.downgrade(config, "20261020_21")
                self.assertNotIn("teaching_presentations", inspect(engine).get_table_names())
                with engine.connect() as connection:
                    self.assertEqual(connection.execute(select(TeachingSessionRecord.session_id)).scalar_one(), "conversation")
                command.downgrade(config, "20260919_20")
                self.assertNotIn("teaching_session_states", inspect(engine).get_table_names())
                with engine.connect() as connection:
                    self.assertEqual(connection.execute(select(SessionRecord.id)).scalar_one(), "conversation")
                command.upgrade(config, "head")
                command.check(config)
            finally:
                engine.dispose()
