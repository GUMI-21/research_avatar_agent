"""Pure template progress tracking and fixed-rule expression policy engine."""

import re
from dataclasses import dataclass
from typing import Literal

from app.adapters.avatar.ports import EmotionCue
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

_ADAPTIVE_CONFIDENCE_THRESHOLD = 0.55
_NEGATIVE_RAW_LABELS = frozenset({"frustrated", "anger", "disgust", "discouraged", "sadness", "fear"})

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
    affective_intent: str | None = None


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


def _decide_adaptive(
    *, llm_avatar: AvatarControl, llm_fallback_reason: Literal["invalid_avatar"] | None,
    event: TeachingEvent, emotion_cue: EmotionCue | None, consecutive_errors: int,
) -> PolicyDecision:
    """Plan teacher expression/action from teaching event + independent emotion cue without mirroring negativity."""
    has_cue = (
        emotion_cue is not None
        and emotion_cue.fallback_reason is None
        and emotion_cue.confidence >= _ADAPTIVE_CONFIDENCE_THRESHOLD
    )
    raw_label = emotion_cue.raw_label.strip().lower() if emotion_cue is not None else ""
    cue_tag = re.sub(r"[^a-z0-9_]+", "_", raw_label).strip("_") or "neutral"

    def _plan(intent: str, avatar: AvatarControl, tag: str) -> PolicyDecision:
        return PolicyDecision(avatar, None, "adaptive", f"adaptive:{intent}:{tag}"[:64], intent)

    # 结课与开课优先保证清晰的教学仪式感；结课在学生正向高置信度时适度增强祝贺幅度。
    if event == "lesson_complete":
        intensity = 0.75 if (has_cue and emotion_cue.state.label is EmotionLabel.HAPPY) else 0.65
        return _plan("celebrate_completion", AvatarControl(expression=EmotionLabel.HAPPY, action=AvatarAction.WAVE, intensity=intensity, duration_ms=1800), cue_tag)
    if event == "lesson_start":
        return _plan("warm_welcome", AvatarControl(expression=EmotionLabel.RELAXED, action=AvatarAction.WAVE, intensity=0.45, duration_ms=1400), cue_tag)
    # 教师绝不镜像学生的愤怒或沮丧，而是按连错与突破状态切换安抚、破冰赞赏或温和鼓励。
    if has_cue and (raw_label in _NEGATIVE_RAW_LABELS or emotion_cue.state.label in (EmotionLabel.ANGRY, EmotionLabel.SAD)):
        if event == "repeated_error" or consecutive_errors >= 2:
            return _plan("empathic_reassurance", AvatarControl(expression=EmotionLabel.RELAXED, action=AvatarAction.IDLE, intensity=0.45, duration_ms=1500), cue_tag)
        if event == "correct_answer":
            return _plan("relief_praise", AvatarControl(expression=EmotionLabel.HAPPY, action=AvatarAction.NOD, intensity=0.65, duration_ms=1200), cue_tag)
        return _plan("warm_encouragement", AvatarControl(expression=EmotionLabel.RELAXED, action=AvatarAction.NOD, intensity=0.40, duration_ms=1100), cue_tag)
    if has_cue and (raw_label == "confused" or (emotion_cue.state.label is EmotionLabel.SURPRISED and emotion_cue.state.valence < 0)):
        return _plan("calm_scaffolding", AvatarControl(expression=EmotionLabel.RELAXED, action=AvatarAction.NOD, intensity=0.35, duration_ms=1000), cue_tag)
    if has_cue and emotion_cue.state.label is EmotionLabel.HAPPY and event == "correct_answer":
        return _plan("enthusiastic_praise", AvatarControl(expression=EmotionLabel.HAPPY, action=AvatarAction.NOD, intensity=0.65, duration_ms=1100), cue_tag)
    # 中性或情绪模块降级时：在普通过渡轮采纳合法非负向 LLM 建议，其余回退固定教学规则表。
    if event == "neutral_turn" and llm_fallback_reason is None and llm_avatar.expression not in (EmotionLabel.ANGRY, EmotionLabel.SAD):
        return _plan("attentive_guidance", llm_avatar.model_copy(), event)
    return PolicyDecision(_RULE_AVATAR_MAP[event].model_copy(), None, "adaptive", f"adaptive:fallback_rule:{event}"[:64], "pedagogical_rule")


class TeachingExpressionPolicyEngine:
    """Resolve the final avatar command under neutral, rule_based, joint_llm, or adaptive policy modes."""

    @staticmethod
    def decide(
        *, policy: ExpressionPolicyMode, llm_avatar: AvatarControl,
        llm_fallback_reason: Literal["invalid_avatar"] | None, event: TeachingEvent,
        emotion_cue: EmotionCue | None = None, consecutive_errors: int = 0,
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
            return _decide_adaptive(
                llm_avatar=llm_avatar, llm_fallback_reason=llm_fallback_reason,
                event=event, emotion_cue=emotion_cue, consecutive_errors=consecutive_errors,
            )
        raise ValueError(f"Unsupported expression policy: {policy}")
