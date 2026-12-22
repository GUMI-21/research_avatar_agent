"""Unit tests for independent text emotion recognition ports and adapters (Phase 2B-1)."""

import asyncio
import io
import time
import unittest

from app.adapters.avatar import (
    DialogueUtterance,
    EmoBertaEmotionAnalyzer,
    HeuristicEmotionAnalyzer,
    NeutralEmotionAnalyzer,
    build_emotion_analyzer,
    format_speaker_context,
    map_raw_emotion_to_state,
)
from app.core.settings import EmotionSettings, get_settings
from app.main import create_app
from app.schemas.chat import EmotionLabel
from logs import log


class EmotionAnalyzerTest(unittest.IsolatedAsyncioTestCase):
    def test_format_speaker_context_tags_history_and_preserves_current_turn(self) -> None:
        history = (
            DialogueUtterance("teacher", "Let's learn あ い う."),
            DialogueUtterance("student", "Is い pronounced i?"),
            DialogueUtterance("teacher", "That's right! Now try う."),
            DialogueUtterance("student", "   "),
        )
        formatted = format_speaker_context(
            "  I keep mixing up う and え!  ",
            history,
            max_history_turns=4,
            max_context_chars=200,
        )
        self.assertEqual(
            formatted,
            "Teacher: Let's learn あ い う. </s> Student: Is い pronounced i? </s> "
            "Teacher: That's right! Now try う. </s> Student: I keep mixing up う and え!",
        )

        # Truncation always keeps the latest student utterance and most recent history that fits.
        truncated = format_speaker_context(
            "Still confused",
            history,
            max_history_turns=4,
            max_context_chars=65,
        )
        self.assertTrue(truncated.endswith("Student: Still confused"))
        self.assertLessEqual(len(truncated), 65)
        self.assertIn("Teacher: That's right! Now try う.", truncated)
        self.assertNotIn("Let's learn", truncated)

        # Oversized single student utterance retains speaker prefix and trailing end.
        huge = format_speaker_context("a" * 30 + "tail-end", (), max_context_chars=24)
        self.assertLessEqual(len(huge), 24)
        self.assertTrue(huge.startswith("Student: "))
        self.assertTrue(huge.endswith("tail-end"))

    def test_map_raw_emotion_covers_meld_seven_classes_aliases_and_unknown_fallback(self) -> None:
        cases = (
            ("neutral", 0.9, EmotionLabel.NEUTRAL, 0.0),
            ("joy", 0.8, EmotionLabel.HAPPY, 0.8),
            ("happy", 0.7, EmotionLabel.HAPPY, 0.7),
            ("relaxed", 0.6, EmotionLabel.RELAXED, 0.6),
            ("calm", 0.5, EmotionLabel.RELAXED, 0.5),
            ("sadness", 0.8, EmotionLabel.SAD, 0.8),
            ("discouraged", 0.75, EmotionLabel.SAD, 0.75),
            ("anger", 0.9, EmotionLabel.ANGRY, 0.9),
            ("disgust", 0.6, EmotionLabel.ANGRY, 0.6),
            ("frustrated", 0.7, EmotionLabel.ANGRY, 0.7),
            ("fear", 0.65, EmotionLabel.SURPRISED, 0.65),
            ("surprise", 0.85, EmotionLabel.SURPRISED, 0.85),
            ("confused", 0.6, EmotionLabel.SURPRISED, 0.6),
            ("unknown_label", 0.99, EmotionLabel.NEUTRAL, 0.0),
        )
        for raw_label, conf, expected_label, expected_intensity in cases:
            with self.subTest(raw_label=raw_label):
                state = map_raw_emotion_to_state(raw_label, conf)
                self.assertEqual(state.label, expected_label)
                self.assertEqual(state.intensity, expected_intensity)
                self.assertGreaterEqual(state.valence, -1.0)
                self.assertLessEqual(state.valence, 1.0)
                self.assertGreaterEqual(state.arousal, 0.0)
                self.assertLessEqual(state.arousal, 1.0)

        # NaN / inf / bool / non-numeric confidences clamp safely to 0.0.
        for bad_conf in (float("nan"), float("inf"), True, "0.8", None):
            state = map_raw_emotion_to_state("joy", bad_conf)  # type: ignore[arg-type]
            self.assertEqual(state.intensity, 0.0)

    async def test_neutral_and_heuristic_analyzers_handle_negation_and_cues(self) -> None:
        neutral = NeutralEmotionAnalyzer()
        ncue = await neutral.analyze_cue("I am super happy!")
        self.assertEqual((ncue.state.label, ncue.source, ncue.fallback_reason), (EmotionLabel.NEUTRAL, "disabled", None))
        self.assertEqual((await neutral.analyze("hi")).label, EmotionLabel.NEUTRAL)

        heuristic = HeuristicEmotionAnalyzer()
        samples = (
            ("I am not happy with my progress.", "discouraged", EmotionLabel.SAD),
            ("I don't understand the difference between い and り.", "confused", EmotionLabel.SURPRISED),
            ("I can't get it at all.", "confused", EmotionLabel.SURPRISED),
            ("I cannot understand this row.", "confused", EmotionLabel.SURPRISED),
            ("I'm not frustrated, I'm fine.", "relaxed", EmotionLabel.RELAXED),
            ("I'm no longer confused now.", "relaxed", EmotionLabel.RELAXED),
            ("I'm not sad anymore.", "relaxed", EmotionLabel.RELAXED),
            ("I can't remember this character at all.", "discouraged", EmotionLabel.SAD),
            ("Ugh, this is so hard and frustrating!", "frustrated", EmotionLabel.ANGRY),
            ("I'm confused, they look mixed up.", "confused", EmotionLabel.SURPRISED),
            ("Whoa, surprised that worked!", "surprise", EmotionLabel.SURPRISED),
            ("Yay, I got it! Thanks, this is fun!", "joy", EmotionLabel.HAPPY),
            ("Okay, I feel relaxed and ready.", "relaxed", EmotionLabel.RELAXED),
            ("Is あ the first vowel?", "neutral", EmotionLabel.NEUTRAL),
        )
        for text, expected_raw, expected_label in samples:
            with self.subTest(text=text):
                cue = await heuristic.analyze_cue(text)
                self.assertEqual(cue.raw_label, expected_raw)
                self.assertEqual(cue.state.label, expected_label)
                self.assertEqual(cue.source, "heuristic")
                self.assertIsNone(cue.fallback_reason)
                self.assertGreaterEqual(cue.latency_ms, 0)
                state = await heuristic.analyze(text)
                self.assertEqual(state.label, expected_label)

    async def test_emoberta_adapter_uses_speaker_context_lazily_and_fails_safe(self) -> None:
        captured: list[str] = []
        created_count = 0

        def fake_factory():
            nonlocal created_count
            created_count += 1

            def _predict(text: str):
                captured.append(text)
                return [[{"label": "neutral", "score": 0.12}, {"label": "joy", "score": 0.88}]]

            return _predict

        # Construction must not eagerly create the pipeline.
        analyzer = EmoBertaEmotionAnalyzer(
            "tae898/emoberta-base",
            timeout_seconds=1.0,
            pipeline_factory=fake_factory,
        )
        self.assertEqual(created_count, 0)

        history = (DialogueUtterance("teacher", "Which vowel is i?"),)
        cue = await analyzer.analyze_cue("Got it, い!", history=history)
        self.assertEqual(created_count, 1)
        self.assertEqual(captured, ["Teacher: Which vowel is i? </s> Student: Got it, い!"])
        self.assertEqual((cue.raw_label, cue.state.label, cue.confidence), ("joy", EmotionLabel.HAPPY, 0.88))
        self.assertEqual((cue.source, cue.fallback_reason), ("emoberta", None))

        # Second call reuses cached pipeline.
        state = await analyzer.analyze("Awesome!")
        self.assertEqual(created_count, 1)
        self.assertEqual(state.label, EmotionLabel.HAPPY)

    async def test_emoberta_concurrent_lazy_load_runs_factory_once(self) -> None:
        created_count = 0

        def slow_init_factory():
            nonlocal created_count
            time.sleep(0.05)
            created_count += 1
            return lambda _text: [{"label": "joy", "score": 0.85}]

        analyzer = EmoBertaEmotionAnalyzer(timeout_seconds=1.0, pipeline_factory=slow_init_factory)
        cues = await asyncio.gather(
            analyzer.analyze_cue("Turn 1"),
            analyzer.analyze_cue("Turn 2"),
            analyzer.analyze_cue("Turn 3"),
        )
        self.assertEqual(created_count, 1)
        self.assertTrue(all(cue.state.label is EmotionLabel.HAPPY for cue in cues))

    async def test_emoberta_caches_missing_dependency_but_not_transient_errors(self) -> None:
        dep_calls = 0

        def missing_factory():
            nonlocal dep_calls
            dep_calls += 1
            raise ModuleNotFoundError("transformers")

        log_buffer = io.StringIO()
        sink_id = log.add(log_buffer, format="{message}")
        try:
            missing_dep = EmoBertaEmotionAnalyzer(pipeline_factory=missing_factory)
            first = await missing_dep.analyze_cue("turn 1")
            second = await missing_dep.analyze_cue("turn 2")
            self.assertEqual(dep_calls, 1)
            self.assertEqual(first.fallback_reason, "emotion_dependency_missing")
            self.assertEqual(second.fallback_reason, "emotion_dependency_missing")
            log.complete()
        finally:
            log.remove(sink_id)
        self.assertEqual(log_buffer.getvalue().count("emotion_dependency_missing"), 1)

        # Transient runtime errors are not cached so subsequent calls can succeed.
        attempts = 0

        def flaky_factory():
            def _predict(_text: str):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise RuntimeError("transient glitch")
                return [{"label": "joy", "score": 0.9}]

            return _predict

        flaky = EmoBertaEmotionAnalyzer(pipeline_factory=flaky_factory)
        c1 = await flaky.analyze_cue("first")
        c2 = await flaky.analyze_cue("second")
        self.assertEqual(c1.fallback_reason, "emotion_inference_error")
        self.assertIsNone(c2.fallback_reason)
        self.assertEqual(c2.state.label, EmotionLabel.HAPPY)

    async def test_emoberta_fallbacks_never_raise_or_log_student_text(self) -> None:
        secret_utterance = "PRIVATE-STUDENT-SENTENCE-XYZ"
        log_buffer = io.StringIO()
        sink_id = log.add(log_buffer, format="{message}")
        try:
            # 1. Missing dependency (ImportError).
            missing_dep = EmoBertaEmotionAnalyzer(
                pipeline_factory=lambda: (_ for _ in ()).throw(ModuleNotFoundError("transformers")),
            )
            c_dep = await missing_dep.analyze_cue(secret_utterance)
            self.assertEqual((c_dep.state.label, c_dep.fallback_reason), (EmotionLabel.NEUTRAL, "emotion_dependency_missing"))

            # 2. Inference timeout.
            def slow_factory():
                def _slow(_text: str):
                    time.sleep(0.25)
                    return [{"label": "joy", "score": 0.9}]

                return _slow

            timed_out = EmoBertaEmotionAnalyzer(timeout_seconds=0.05, pipeline_factory=slow_factory)
            c_to = await timed_out.analyze_cue(secret_utterance)
            self.assertEqual((c_to.state.label, c_to.fallback_reason), (EmotionLabel.NEUTRAL, "emotion_timeout"))

            # 3. Malformed pipeline output.
            bad_out = EmoBertaEmotionAnalyzer(pipeline_factory=lambda: (lambda _t: [{"label": "", "score": 9.9}]))
            c_bad = await bad_out.analyze_cue(secret_utterance)
            self.assertEqual((c_bad.state.label, c_bad.fallback_reason), (EmotionLabel.NEUTRAL, "emotion_inference_error"))

            # 4. Unexpected runtime exception.
            broken = EmoBertaEmotionAnalyzer(
                pipeline_factory=lambda: (lambda _t: (_ for _ in ()).throw(RuntimeError("boom"))),
            )
            c_err = await broken.analyze_cue(secret_utterance)
            self.assertEqual((c_err.state.label, c_err.fallback_reason), (EmotionLabel.NEUTRAL, "emotion_inference_error"))
            log.complete()
        finally:
            log.remove(sink_id)

        self.assertNotIn(secret_utterance, log_buffer.getvalue())

    async def test_factory_and_create_app_mount_configured_emotion_analyzer(self) -> None:
        self.assertIsInstance(build_emotion_analyzer(EmotionSettings(provider="disabled")), NeutralEmotionAnalyzer)
        self.assertIsInstance(build_emotion_analyzer(EmotionSettings(provider="heuristic")), HeuristicEmotionAnalyzer)
        self.assertIsInstance(build_emotion_analyzer(EmotionSettings(provider="emoberta")), EmoBertaEmotionAnalyzer)

        app = create_app(get_settings())
        try:
            self.assertIsInstance(app.state.emotion_analyzer, HeuristicEmotionAnalyzer)
        finally:
            await app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
