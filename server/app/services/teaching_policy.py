"""Pure template progress tracking and fixed-rule expression policy engine."""

import re
from dataclasses import dataclass
from typing import Literal

from app.schemas.avatar import AvatarControl
from app.schemas.chat import AvatarAction, EmotionLabel
from app.schemas.teaching import (
    ExpressionPolicyMode, LessonTemplate, TeachingSessionRead, TeachingStage,
)

TeachingEvent = Literal[
    "lesson_start", "correct_answer", "incorrect_answer",
    "repeated_error", "hint_request", "lesson_complete", "neutral_turn",
]

# 仅匹配可观察的显式话轮提示词，不做任何学习者内心情绪或掌握度推断。
_HINT_CUES = re.compile(r"(?:\bhint\b|\bhelp\b|\b(?:show|explain|say|once) again\b|\brepeat\b|\bdon['’]t know\b|\bdo not know\b|\bnot sure\b)", re.IGNORECASE)
_ERROR_CUES = re.compile(r"(?:\bnot quite\b|\bnot (?:quite\s+)?(?:correct|right)\b|\b(?:isn['’]t|is not)\s+(?:quite\s+)?(?:correct|right)\b|\balmost\b|\bactually\b|\btry again\b|\bclose\b|\bincorrect\b)", re.IGNORECASE)
_CORRECT_CUES = re.compile(r"(?:\bthat['’]s right\b|\bthat is right\b|\bcorrect\b|\bwell done\b|\bgreat job\b|\bexactly\b|\bnice work\b|\bspot on\b)", re.IGNORECASE)

_RULE_AVATAR_MAP: dict[TeachingEvent, AvatarControl] = {
    "lesson_start": AvatarControl(expression=EmotionLabel.RELAXED, action=AvatarAction.WAVE, intensity=0.4, duration_ms=1400),
    "correct_answer": AvatarControl(expression=EmotionLabel.HAPPY, action=AvatarAction.NOD, intensity=0.5, duration_ms=900),
    "incorrect_answer": AvatarControl(expression=EmotionLabel.NEUTRAL, action=AvatarAction.NOD, intensity=0.25, duration_ms=700),
    "repeated_error": AvatarControl(expression=EmotionLabel.RELAXED, action=AvatarAction.IDLE, intensity=0.35, duration_ms=1200),
    "hint_request": AvatarControl(expression=EmotionLabel.NEUTRAL, action=AvatarAction.NOD, intensity=0.25, duration_ms=700),
    "lesson_complete": AvatarControl(expression=EmotionLabel.HAPPY, action=AvatarAction.WAVE, intensity=0.65, duration_ms=1800),
    "neutral_turn": AvatarControl(),
}


@dataclass(frozen=True)
class TeachingProgressUpdate:
    """Deterministic next-state proposal derived from template rules and visible turn cues."""

    event: TeachingEvent
    next_stage: TeachingStage
    next_item_index: int
    next_consecutive_errors: int
    lesson_completed: bool


@dataclass(frozen=True)
class PolicyDecision:
    """Auditable avatar presentation choice produced by an expression policy condition."""

    avatar: AvatarControl
    fallback_reason: Literal["invalid_avatar"] | None
    expression_policy: ExpressionPolicyMode
    policy_reason: str


def _pick_stage(
    template: LessonTemplate, *preferred: TeachingStage, fallback: TeachingStage,
) -> TeachingStage:
    # 所有状态推进都必须收敛到课节模板声明的合法阶段集合内。
    for candidate in preferred:
        if candidate in template.stages:
            return candidate
    return fallback if fallback in template.stages else template.stages[0]


def evaluate_progress(
    user_message: str, assistant_reply: str, state: TeachingSessionRead, template: LessonTemplate,
) -> TeachingProgressUpdate:
    """Evaluate one teaching turn against template stages/items using observable text cues."""
    total_items = len(template.items)
    current_index = min(state.current_item_index, total_items) if total_items > 0 else state.current_item_index
    if state.completed_turns == 0:
        next_stage = template.stages[1] if len(template.stages) > 1 else template.stages[0]
        return TeachingProgressUpdate("lesson_start", next_stage, current_index, 0, state.lesson_completed)
    if _HINT_CUES.search(user_message):
        stage = _pick_stage(template, fallback=state.current_stage)
        return TeachingProgressUpdate("hint_request", stage, current_index, state.consecutive_errors, state.lesson_completed)
    # 纠错线索优先于肯定词判断，避免“Close, not quite... the correct answer is...”被误判答对。
    if _ERROR_CUES.search(assistant_reply):
        next_errors = state.consecutive_errors + 1
        event: TeachingEvent = "repeated_error" if next_errors >= 2 else "incorrect_answer"
        stage = _pick_stage(template, "feedback", fallback=state.current_stage)
        return TeachingProgressUpdate(event, stage, current_index, next_errors, state.lesson_completed)
    if _CORRECT_CUES.search(assistant_reply):
        next_index = min(current_index + 1, total_items) if total_items > 0 else current_index
        no_remaining = next_index >= total_items
        completed_now = (total_items > 0 and no_remaining) or (
            no_remaining and (state.completed_turns + 1) >= template.completion_turns_target
        )
        if completed_now and not state.lesson_completed:
            return TeachingProgressUpdate("lesson_complete", template.stages[-1], next_index, 0, True)
        # 已结课后的复习答对保持在末阶段（如 review），不退回 practice 也不重复触发结课挥手。
        stage = template.stages[-1] if state.lesson_completed else _pick_stage(template, "practice", fallback=state.current_stage)
        return TeachingProgressUpdate("correct_answer", stage, next_index, 0, state.lesson_completed)
    stage = _pick_stage(template, fallback=state.current_stage)
    return TeachingProgressUpdate("neutral_turn", stage, current_index, state.consecutive_errors, state.lesson_completed)


class TeachingExpressionPolicyEngine:
    """Resolve the final avatar command under neutral, rule_based, or joint_llm policy modes."""

    @staticmethod
    def decide(
        *, policy: ExpressionPolicyMode, llm_avatar: AvatarControl,
        llm_fallback_reason: Literal["invalid_avatar"] | None, event: TeachingEvent,
    ) -> PolicyDecision:
        """Select the bounded avatar control and audit reason for the configured policy."""
        if policy == "joint_llm":
            reason = "llm_fallback_neutral" if llm_fallback_reason else "llm_suggested"
            return PolicyDecision(llm_avatar.model_copy(), llm_fallback_reason, "joint_llm", reason)
        if policy == "neutral":
            return PolicyDecision(AvatarControl(), None, "neutral", "neutral_baseline")
        if policy == "rule_based":
            return PolicyDecision(_RULE_AVATAR_MAP[event].model_copy(), None, "rule_based", f"rule:{event}")
        if policy == "adaptive":
            # 2B 接入独立 EmotionAnalyzer 前禁止静默降级，确保实验组边界严格隔离。
            raise ValueError("Adaptive expression policy is not enabled yet")
        raise ValueError(f"Unsupported expression policy: {policy}")
