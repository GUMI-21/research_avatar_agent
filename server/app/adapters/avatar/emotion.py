"""Independent text emotion recognition adapters (heuristic baseline and lazy EmoBERTa)."""

import asyncio, math, re, threading
from collections.abc import Callable
from time import perf_counter
from typing import Any

from app.adapters.avatar.ports import DialogueUtterance, EmotionAnalyzer, EmotionCue
from app.core.settings import EmotionSettings
from app.schemas.chat import EmotionLabel, EmotionState
from logs import log

_NEUTRAL = EmotionState(label=EmotionLabel.NEUTRAL, valence=0.0, arousal=0.15, intensity=0.0)
_DEP_MISSING = object()
_ALIASES = {"happy": "joy", "calm": "relaxed", "sad": "sadness", "angry": "anger", "surprised": "surprise"}

# MELD/EmoBERTa 7 类及常见教学情绪标签到系统有界 EmotionState (label, valence, arousal) 的映射。
_PROFILES: dict[str, tuple[EmotionLabel, float, float]] = {
    "neutral": (EmotionLabel.NEUTRAL, 0.0, 0.15), "joy": (EmotionLabel.HAPPY, 0.75, 0.65),
    "relaxed": (EmotionLabel.RELAXED, 0.45, 0.25), "sadness": (EmotionLabel.SAD, -0.65, 0.30),
    "discouraged": (EmotionLabel.SAD, -0.60, 0.30), "anger": (EmotionLabel.ANGRY, -0.75, 0.80),
    "disgust": (EmotionLabel.ANGRY, -0.65, 0.60), "frustrated": (EmotionLabel.ANGRY, -0.60, 0.70),
    "fear": (EmotionLabel.SURPRISED, -0.55, 0.75), "surprise": (EmotionLabel.SURPRISED, 0.20, 0.75),
    "confused": (EmotionLabel.SURPRISED, -0.25, 0.55),
}

# 否定与负向情绪线索优先于正向词匹配；否定负向词优先于一般负向词，避免极性反转。
_HEURISTIC_RULES: tuple[tuple[str, float, re.Pattern[str]], ...] = (
    ("discouraged", 0.68, re.compile(r"\b(?:not\s+(?:happy|fun|good|great|easy)|don['’]t\s+like)\b", re.I)),
    ("confused", 0.65, re.compile(r"\b(?:not\s+(?:sure|clear|confident)|doesn['’]t\s+make\s+sense|(?:don['’]t|do\s+not|can['’]t|cannot)\s+(?:understand|get)|don['’]t\s+know)\b", re.I)),
    ("relaxed", 0.64, re.compile(r"\b(?:not|no\s+longer|never)\s+(?:really\s+)?(?:frustrat\w*|angry|mad|upset|sad|discouraged|confused|stuck|lost|annoy\w*)\b", re.I)),
    ("frustrated", 0.78, re.compile(r"\b(?:frustrat\w*|annoy\w*|ugh|hate|too\s+hard|so\s+hard|impossible|angry|mad|stuck)\b", re.I)),
    ("discouraged", 0.74, re.compile(r"\b(?:give\s+up|can['’]t\s+remember|cannot\s+remember|keep\s+forgetting|discouraged|hopeless|terrible\s+at|bad\s+at|sad)\b", re.I)),
    ("confused", 0.72, re.compile(r"\b(?:confused|confusing|mixed\s+up|mix\s+up|huh|lost)\b", re.I)),
    ("surprise", 0.70, re.compile(r"\b(?:surprised|whoa|wow|oh\s+really)\b", re.I)),
    ("joy", 0.78, re.compile(r"\b(?:happy|awesome|great|love|fun|yay|got\s+it|makes\s+sense|thank\s+you|thanks|excited|nice|cool|easy)\b", re.I)),
    ("relaxed", 0.62, re.compile(r"\b(?:relaxed|calm|ready|okay|ok|fine|steady|no\s+rush|sounds\s+good)\b", re.I)),
)


def format_speaker_context(
    text: str, history: tuple[DialogueUtterance, ...] = (), *,
    max_history_turns: int = 4, max_context_chars: int = 1200, separator: str = " </s> ",
) -> str:
    """Build EmoBERTa-style speaker-tagged context while preserving the current student turn."""
    limit = max(16, max_context_chars)
    current = f"Student: {' '.join(text.split())}"
    if len(current) > limit:
        # 超长时优先保留说话人前缀与当前话语尾部，确保最新学生表达不被截断。
        prefix = "Student: "
        return prefix + current[len(current) - (limit - len(prefix)):] if limit > len(prefix) else current[-limit:]
    parts, used = [current], len(current)
    for item in reversed(history[-max_history_turns:] if max_history_turns > 0 else ()):
        cleaned = " ".join(item.text.split())
        if not cleaned:
            continue
        segment = f"{'Teacher' if item.speaker == 'teacher' else 'Student'}: {cleaned}"
        if used + len(separator) + len(segment) > limit:
            break
        parts.append(segment)
        used += len(separator) + len(segment)
    return separator.join(reversed(parts))


def map_raw_emotion_to_state(raw_label: str, confidence: float) -> EmotionState:
    """Map MELD/EmoBERTa or teaching emotion labels to a bounded EmotionState."""
    conf = 0.0 if (isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence)) else max(0.0, min(1.0, float(confidence)))
    key = raw_label.strip().lower()
    profile = _PROFILES.get(_ALIASES.get(key, key))
    if profile is None or profile[0] is EmotionLabel.NEUTRAL:
        return _NEUTRAL.model_copy()
    label, base_v, base_a = profile
    return EmotionState(label=label, valence=max(-1.0, min(1.0, round(base_v * conf, 4))), arousal=max(0.0, min(1.0, round(base_a * conf, 4))), intensity=round(conf, 4))


class _BaseEmotionAnalyzer:
    async def analyze(self, text: str, *, language: str = "en", history: tuple[DialogueUtterance, ...] = ()) -> EmotionState:
        return (await self.analyze_cue(text, language=language, history=history)).state  # type: ignore[attr-defined]


class NeutralEmotionAnalyzer(_BaseEmotionAnalyzer):
    """Zero-cost disabled analyzer that always returns neutral affect."""

    async def analyze_cue(self, text: str, *, language: str = "en", history: tuple[DialogueUtterance, ...] = ()) -> EmotionCue:
        return EmotionCue(_NEUTRAL.model_copy(), "neutral", 1.0, "disabled", 0)


class HeuristicEmotionAnalyzer(_BaseEmotionAnalyzer):
    """Deterministic zero-dependency emotion cue baseline tailored for kana tutoring."""

    async def analyze_cue(self, text: str, *, language: str = "en", history: tuple[DialogueUtterance, ...] = ()) -> EmotionCue:
        started, cleaned = perf_counter(), " ".join(text.split())
        raw_label, conf = next(((lbl, sc) for lbl, sc, pat in _HEURISTIC_RULES if pat.search(cleaned)), ("neutral", 1.0))
        return EmotionCue(map_raw_emotion_to_state(raw_label, conf), raw_label, conf, "heuristic", max(0, int((perf_counter() - started) * 1000)))


def _extract_top_prediction(raw_output: Any) -> tuple[str, float] | None:
    # 兼容 HuggingFace pipeline 返回的 dict / [dict] / [[dict, ...]] 三种常见形态。
    candidates = raw_output[0] if (isinstance(raw_output, list) and raw_output and isinstance(raw_output[0], list)) else (raw_output if isinstance(raw_output, list) else ([raw_output] if isinstance(raw_output, dict) else ()))
    valid = [
        (e["label"].strip().lower(), float(e["score"])) for e in candidates
        if isinstance(e, dict) and isinstance(e.get("label"), str) and e["label"].strip()
        and not isinstance(e.get("score"), bool) and isinstance(e.get("score"), (int, float))
        and math.isfinite(e["score"]) and 0.0 <= float(e["score"]) <= 1.0
    ]
    return max(valid, key=lambda pair: pair[1]) if valid else None


class EmoBertaEmotionAnalyzer(_BaseEmotionAnalyzer):
    """Lazy-loaded local HuggingFace EmoBERTa adapter with timeout and neutral fail-safe."""

    def __init__(self, model: str = "tae898/emoberta-base", *, timeout_seconds: float = 2.0, max_history_turns: int = 4, max_context_chars: int = 1200, pipeline_factory: Callable[[], Any] | None = None) -> None:
        self._model, self._timeout, self._max_history, self._max_chars = model, timeout_seconds, max_history_turns, max_context_chars
        self._pipeline_factory, self._pipeline, self._lock, self._dependency_missing = pipeline_factory, None, threading.Lock(), False

    def _infer(self, formatted_context: str) -> Any:
        # 用互斥锁保护懒加载与推理，避免并发重复载入模型权重或 tokenizer 线程竞态。
        with self._lock:
            if self._dependency_missing:
                return _DEP_MISSING
            if self._pipeline is None:
                try:
                    if self._pipeline_factory is None:
                        from transformers import pipeline  # type: ignore[import-not-found]
                        self._pipeline = pipeline("text-classification", model=self._model, top_k=1)
                    else:
                        self._pipeline = self._pipeline_factory()
                except (ImportError, ModuleNotFoundError):
                    self._dependency_missing = True
                    raise
            return self._pipeline(formatted_context)

    async def analyze_cue(self, text: str, *, language: str = "en", history: tuple[DialogueUtterance, ...] = ()) -> EmotionCue:
        # 缺失依赖已缓存时直接 O(1) 返回降级结果，不重复起线程或刷屏告警。
        if self._dependency_missing:
            return EmotionCue(_NEUTRAL.model_copy(), "neutral", 0.0, "emoberta", 0, "emotion_dependency_missing")
        started = perf_counter()
        formatted = format_speaker_context(text, history, max_history_turns=self._max_history, max_context_chars=self._max_chars)
        try:
            raw_output = await asyncio.wait_for(asyncio.to_thread(self._infer, formatted), timeout=self._timeout)
        except Exception as error:
            reason = "emotion_dependency_missing" if isinstance(error, ImportError) else ("emotion_timeout" if isinstance(error, TimeoutError) else "emotion_inference_error")
            return self._fallback(reason, started, error)
        if raw_output is _DEP_MISSING:
            return EmotionCue(_NEUTRAL.model_copy(), "neutral", 0.0, "emoberta", 0, "emotion_dependency_missing")
        parsed = _extract_top_prediction(raw_output)
        latency_ms = max(0, int((perf_counter() - started) * 1000))
        if parsed is None:
            log.warning("emotion_analyzer_invalid_output provider=emoberta model={}", self._model)
            return EmotionCue(_NEUTRAL.model_copy(), "neutral", 0.0, "emoberta", latency_ms, "emotion_inference_error")
        return EmotionCue(map_raw_emotion_to_state(parsed[0], parsed[1]), parsed[0], parsed[1], "emoberta", latency_ms)

    def _fallback(self, reason: str, started: float, error: Exception) -> EmotionCue:
        # 仅记录脱敏元信息，绝不向日志输出学生原文。
        log.warning("emotion_analyzer_fallback provider=emoberta model={} reason={} error_type={}", self._model, reason, type(error).__name__)
        return EmotionCue(_NEUTRAL.model_copy(), "neutral", 0.0, "emoberta", max(0, int((perf_counter() - started) * 1000)), reason)


def build_emotion_analyzer(settings: EmotionSettings) -> EmotionAnalyzer:
    """Build the configured independent emotion analyzer without triggering model downloads."""
    if settings.provider == "disabled":
        return NeutralEmotionAnalyzer()
    if settings.provider == "heuristic":
        return HeuristicEmotionAnalyzer()
    return EmoBertaEmotionAnalyzer(settings.model, timeout_seconds=settings.timeout_seconds, max_history_turns=settings.max_history_turns, max_context_chars=settings.max_context_chars)
