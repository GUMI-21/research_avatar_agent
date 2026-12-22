"""Unit tests for template progress tracking and fixed-rule expression policies."""

import unittest
from datetime import datetime, timezone

from app.adapters.avatar import EmotionCue, map_raw_emotion_to_state
from app.core.settings import SERVER_ROOT
from app.schemas.avatar import AvatarControl
from app.schemas.chat import AvatarAction, EmotionLabel
from app.schemas.teaching import LessonTemplate, TeachingSessionRead
from app.services.courses import CourseCatalog
from app.services.teaching_policy import (
    TeachingEvent,
    TeachingExpressionPolicyEngine,
    evaluate_progress,
)


def _state(**overrides: object) -> TeachingSessionRead:
    now = datetime.now(timezone.utc)
    payload: dict[str, object] = {
        "session_id": "sess-1",
        "course_id": "gojuon-en",
        "lesson_id": "hiragana-vowels",
        "course_version": "a" * 64,
        "expression_policy": "rule_based",
        "current_stage": "intro",
        "current_item_index": 0,
        "consecutive_errors": 0,
        "lesson_completed": False,
        "completed_turns": 0,
        "state_version": 1,
        "created_at": now,
        "updated_at": now,
    }
    payload.update(overrides)
    return TeachingSessionRead.model_validate(payload)


class TeachingPolicyTest(unittest.TestCase):
    def test_policy_engine_handles_all_four_conditions(self) -> None:
        llm_control = AvatarControl(
            expression=EmotionLabel.HAPPY, action=AvatarAction.NOD, intensity=0.45, duration_ms=850,
        )

        # joint_llm preserves model suggestion and fallback audit reason.
        joint_ok = TeachingExpressionPolicyEngine.decide(
            policy="joint_llm", llm_avatar=llm_control, llm_fallback_reason=None, event="correct_answer",
        )
        self.assertEqual(joint_ok.avatar, llm_control)
        self.assertIsNot(joint_ok.avatar, llm_control)
        self.assertIsNone(joint_ok.fallback_reason)
        self.assertEqual(joint_ok.policy_reason, "llm_suggested")

        joint_fb = TeachingExpressionPolicyEngine.decide(
            policy="joint_llm", llm_avatar=AvatarControl(), llm_fallback_reason="invalid_avatar", event="correct_answer",
        )
        self.assertEqual(joint_fb.fallback_reason, "invalid_avatar")
        self.assertEqual(joint_fb.policy_reason, "llm_fallback_neutral")

        # neutral baseline forces neutral/idle regardless of LLM suggestion or event.
        neutral = TeachingExpressionPolicyEngine.decide(
            policy="neutral", llm_avatar=llm_control, llm_fallback_reason="invalid_avatar", event="lesson_complete",
        )
        self.assertEqual(neutral.avatar, AvatarControl())
        self.assertIsNone(neutral.fallback_reason)
        self.assertEqual(neutral.expression_policy, "neutral")
        self.assertEqual(neutral.policy_reason, "neutral_baseline")

        # adaptive policy resolves bounded teacher affect and affective_intent without mirroring negativity.
        frustrated = EmotionCue(map_raw_emotion_to_state("frustrated", 0.80), "frustrated", 0.80, "heuristic", 1)
        adaptive_reassure = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=llm_control, llm_fallback_reason=None,
            event="repeated_error", emotion_cue=frustrated, consecutive_errors=2,
        )
        self.assertEqual(adaptive_reassure.avatar, AvatarControl(expression=EmotionLabel.RELAXED, action=AvatarAction.IDLE, intensity=0.45, duration_ms=1500))
        self.assertEqual(adaptive_reassure.affective_intent, "empathic_reassurance")
        self.assertEqual(adaptive_reassure.policy_reason, "adaptive:empathic_reassurance:frustrated")
        self.assertLessEqual(len(adaptive_reassure.policy_reason), 64)

    def test_adaptive_policy_plans_pedagogical_affect_across_emotions_and_fallbacks(self) -> None:
        def cue(raw: str, conf: float = 0.78, fallback: str | None = None) -> EmotionCue:
            return EmotionCue(map_raw_emotion_to_state(raw, conf), raw, conf, "heuristic", 2, fallback)

        calm_llm = AvatarControl(expression=EmotionLabel.RELAXED, action=AvatarAction.NOD, intensity=0.3, duration_ms=800)
        angry_llm = AvatarControl(expression=EmotionLabel.ANGRY, action=AvatarAction.IDLE, intensity=0.8, duration_ms=1000)

        # Lesson start & completion (positive cue boosts completion intensity to 0.75).
        d_start = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=angry_llm, llm_fallback_reason=None, event="lesson_start", emotion_cue=cue("neutral", 0.9),
        )
        self.assertEqual((d_start.affective_intent, d_start.avatar.expression, d_start.avatar.action, d_start.avatar.intensity), ("warm_welcome", EmotionLabel.RELAXED, AvatarAction.WAVE, 0.45))

        d_done_pos = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=calm_llm, llm_fallback_reason=None, event="lesson_complete", emotion_cue=cue("joy", 0.8),
        )
        self.assertEqual((d_done_pos.affective_intent, d_done_pos.avatar.intensity, d_done_pos.avatar.action), ("celebrate_completion", 0.75, AvatarAction.WAVE))

        d_done_neu = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=calm_llm, llm_fallback_reason=None, event="lesson_complete", emotion_cue=cue("neutral", 0.9),
        )
        self.assertEqual((d_done_neu.affective_intent, d_done_neu.avatar.intensity), ("celebrate_completion", 0.65))

        # Negative emotions never mirror ANGRY/SAD: breakthrough -> relief_praise, other -> warm_encouragement.
        d_relief = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=angry_llm, llm_fallback_reason=None, event="correct_answer", emotion_cue=cue("discouraged", 0.75), consecutive_errors=0,
        )
        self.assertEqual((d_relief.affective_intent, d_relief.avatar.expression, d_relief.avatar.action, d_relief.avatar.intensity), ("relief_praise", EmotionLabel.HAPPY, AvatarAction.NOD, 0.65))

        d_encourage = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=angry_llm, llm_fallback_reason=None, event="incorrect_answer", emotion_cue=cue("anger", 0.8), consecutive_errors=1,
        )
        self.assertEqual((d_encourage.affective_intent, d_encourage.avatar.expression, d_encourage.avatar.action, d_encourage.avatar.intensity), ("warm_encouragement", EmotionLabel.RELAXED, AvatarAction.NOD, 0.40))

        # Confused -> calm_scaffolding; happy + correct -> enthusiastic_praise.
        d_conf = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=angry_llm, llm_fallback_reason=None, event="hint_request", emotion_cue=cue("confused", 0.7),
        )
        self.assertEqual((d_conf.affective_intent, d_conf.avatar.expression, d_conf.avatar.action, d_conf.avatar.intensity), ("calm_scaffolding", EmotionLabel.RELAXED, AvatarAction.NOD, 0.35))

        d_praise = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=calm_llm, llm_fallback_reason=None, event="correct_answer", emotion_cue=cue("joy", 0.8),
        )
        self.assertEqual((d_praise.affective_intent, d_praise.avatar.expression, d_praise.avatar.action, d_praise.avatar.intensity), ("enthusiastic_praise", EmotionLabel.HAPPY, AvatarAction.NOD, 0.65))

        # Neutral/degraded fallback: neutral_turn uses valid non-negative LLM suggestion, blocks negative LLM avatar.
        d_att = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=calm_llm, llm_fallback_reason=None, event="neutral_turn", emotion_cue=cue("neutral", 0.9),
        )
        self.assertEqual((d_att.affective_intent, d_att.avatar), ("attentive_guidance", calm_llm))

        d_block_neg = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=angry_llm, llm_fallback_reason=None, event="neutral_turn", emotion_cue=cue("neutral", 0.9),
        )
        self.assertEqual((d_block_neg.affective_intent, d_block_neg.avatar), ("pedagogical_rule", AvatarControl()))

        d_degraded = TeachingExpressionPolicyEngine.decide(
            policy="adaptive", llm_avatar=calm_llm, llm_fallback_reason=None, event="correct_answer",
            emotion_cue=cue("frustrated", 0.9, fallback="emotion_timeout"),
        )
        self.assertEqual((d_degraded.affective_intent, d_degraded.policy_reason), ("pedagogical_rule", "adaptive:fallback_rule:correct_answer"))

    def test_rule_based_maps_all_seven_events_deterministically(self) -> None:
        expected: dict[TeachingEvent, tuple[EmotionLabel, AvatarAction, float, int]] = {
            "lesson_start": (EmotionLabel.RELAXED, AvatarAction.WAVE, 0.4, 1400),
            "correct_answer": (EmotionLabel.HAPPY, AvatarAction.NOD, 0.5, 900),
            "incorrect_answer": (EmotionLabel.NEUTRAL, AvatarAction.NOD, 0.25, 700),
            "repeated_error": (EmotionLabel.RELAXED, AvatarAction.IDLE, 0.35, 1200),
            "hint_request": (EmotionLabel.NEUTRAL, AvatarAction.NOD, 0.25, 700),
            "lesson_complete": (EmotionLabel.HAPPY, AvatarAction.WAVE, 0.65, 1800),
            "neutral_turn": (EmotionLabel.NEUTRAL, AvatarAction.IDLE, 0.0, 0),
        }
        llm_override = AvatarControl(
            expression=EmotionLabel.ANGRY, action=AvatarAction.WAVE, intensity=0.9, duration_ms=5000,
        )
        for event, (expr, action, intensity, duration) in expected.items():
            with self.subTest(event=event):
                decision = TeachingExpressionPolicyEngine.decide(
                    policy="rule_based",
                    llm_avatar=llm_override,
                    llm_fallback_reason="invalid_avatar",
                    event=event,
                )
                self.assertEqual(decision.avatar.expression, expr)
                self.assertEqual(decision.avatar.action, action)
                self.assertEqual(decision.avatar.intensity, intensity)
                self.assertEqual(decision.avatar.duration_ms, duration)
                self.assertIsNone(decision.fallback_reason)
                self.assertEqual(decision.expression_policy, "rule_based")
                self.assertEqual(decision.policy_reason, f"rule:{event}")
                # Mutating returned AvatarControl must not corrupt the shared rule table.
                decision.avatar.intensity = 1.0
                fresh = TeachingExpressionPolicyEngine.decide(
                    policy="rule_based", llm_avatar=llm_override, llm_fallback_reason=None, event=event,
                )
                self.assertEqual(fresh.avatar.intensity, intensity)

    def test_simulated_full_hiragana_vowels_lesson_progresses_to_completion(self) -> None:
        course = CourseCatalog((SERVER_ROOT.parent / "courses",)).get("gojuon-en")
        assert course is not None
        template = course.lesson_template("hiragana-vowels")

        state = _state(current_stage=template.stages[0], completed_turns=0)

        def step(user_msg: str, reply: str):
            nonlocal state
            update = evaluate_progress(user_msg, reply, state, template)
            state = state.model_copy(update={
                "current_stage": update.next_stage,
                "current_item_index": update.next_item_index,
                "consecutive_errors": update.next_consecutive_errors,
                "lesson_completed": update.lesson_completed,
                "completed_turns": state.completed_turns + 1,
                "state_version": state.state_version + 1,
            })
            return update

        # Turn 0: opening introduces vowels and moves intro -> demo.
        u0 = step("Let's start", "Let's learn あ (a), い (i), う (u), え (e), お (o). Which one is 'a'?")
        self.assertEqual((u0.event, u0.next_stage, u0.next_item_index, u0.lesson_completed), ("lesson_start", "demo", 0, False))

        # Turn 1: first correct answer advances item 0 -> 1 and enters practice.
        u1 = step("あ", "That's right! あ is a. Which character is i?")
        self.assertEqual((u1.event, u1.next_stage, u1.next_item_index, u1.next_consecutive_errors), ("correct_answer", "practice", 1, 0))

        # Turn 2: first mistake (reply also mentions 'correct', error cue must take precedence).
        u2 = step("う", "Not quite! The correct reading of う is u. Try again for i.")
        self.assertEqual((u2.event, u2.next_stage, u2.next_item_index, u2.next_consecutive_errors), ("incorrect_answer", "feedback", 1, 1))

        # Turn 3: second consecutive mistake escalates to repeated_error.
        u3 = step("え", "Almost! Actually え is e, let's look closely at い.")
        self.assertEqual((u3.event, u3.next_stage, u3.next_item_index, u3.next_consecutive_errors), ("repeated_error", "feedback", 1, 2))

        # Turn 4: explicit hint request preserves index and consecutive_errors.
        u4 = step("I'm not sure, can I have a hint?", "Sure, い has two short curved strokes and sounds like i.")
        self.assertEqual((u4.event, u4.next_item_index, u4.next_consecutive_errors), ("hint_request", 1, 2))

        # Turns 5..7: three more correct answers advance items 2, 3, 4 and reset error streak.
        for expected_idx, reply in (
            (2, "Correct! い is i. Next, which one is u?"),
            (3, "Well done! う is u. Which one is e?"),
            (4, "Great job! え is e. Finally, which one is o?"),
        ):
            u = step("answer", reply)
            self.assertEqual((u.event, u.next_stage, u.next_item_index, u.next_consecutive_errors, u.lesson_completed),
                             ("correct_answer", "practice", expected_idx, 0, False))

        # Turn 8: fifth vowel completes all 5 items and moves to review.
        u_done = step("お", "Spot on! お is o. You covered all five vowels.")
        self.assertEqual((u_done.event, u_done.next_stage, u_done.next_item_index, u_done.lesson_completed),
                         ("lesson_complete", "review", 5, True))

        # Post-completion review correct turn stays in review and does not re-trigger lesson_complete.
        u_review = step("お is o!", "That's right! Nice review of お.")
        self.assertEqual((u_review.event, u_review.next_stage, u_review.lesson_completed), ("correct_answer", "review", True))

        # Post-completion neutral turn preserves lesson_completed=True.
        u_after = step("Thanks!", "You're welcome! Feel free to practice anytime.")
        self.assertEqual((u_after.event, u_after.next_stage, u_after.lesson_completed), ("neutral_turn", "review", True))

    def test_negated_error_cues_and_narrowed_hint_cues_avoid_misclassification(self) -> None:
        template = LessonTemplate(lesson_id="hiragana-vowels", title="Vowels", items=("あ (a)", "い (i)"))
        state = _state(current_stage="practice", completed_turns=1, current_item_index=0)

        for reply in (
            "Sorry, that is not correct. Please look at い again.",
            "That is not right; う is pronounced u.",
            "That isn't quite right.",
        ):
            with self.subTest(reply=reply):
                update = evaluate_progress("う", reply, state, template)
                self.assertEqual(update.event, "incorrect_answer")
                self.assertEqual(update.next_consecutive_errors, 1)
                self.assertEqual(update.next_item_index, 0)

        # Saying "I tried again" should not hijack a genuine correct answer into hint_request.
        retry_ok = evaluate_progress("I tried again, is it い?", "That's right! い is i.", state, template)
        self.assertEqual((retry_ok.event, retry_ok.next_item_index), ("correct_answer", 1))

        # Explicit "show again" still triggers hint_request.
        ask_again = evaluate_progress("Could you show again?", "Here are the five vowels.", state, template)
        self.assertEqual((ask_again.event, ask_again.next_item_index), ("hint_request", 0))

    def test_itemless_and_single_stage_templates_keep_valid_stages(self) -> None:
        template = LessonTemplate(
            lesson_id="free-drill",
            title="Free Drill",
            stages=("practice",),
            items=(),
            completion_turns_target=3,
        )
        s0 = _state(lesson_id="free-drill", current_stage="practice", completed_turns=0)
        u0 = evaluate_progress("Hi", "Welcome!", s0, template)
        self.assertEqual((u0.event, u0.next_stage, u0.lesson_completed), ("lesson_start", "practice", False))

        s1 = s0.model_copy(update={"completed_turns": 1})
        u1 = evaluate_progress("a", "Not quite, try again.", s1, template)
        self.assertEqual((u1.event, u1.next_stage, u1.next_consecutive_errors), ("incorrect_answer", "practice", 1))

        s2 = s0.model_copy(update={"completed_turns": 2})
        u2 = evaluate_progress("a", "Exactly right!", s2, template)
        self.assertEqual((u2.event, u2.next_stage, u2.lesson_completed), ("lesson_complete", "practice", True))


if __name__ == "__main__":
    unittest.main()
