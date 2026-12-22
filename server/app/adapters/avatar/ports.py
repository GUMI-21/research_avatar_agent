"""Optional speech and independent affect ports."""

from dataclasses import dataclass
from typing import Literal, Protocol

from app.schemas.chat import EmotionState


@dataclass(frozen=True)
class SynthesizedSpeech:
    content: bytes
    media_type: str


@dataclass(frozen=True)
class DialogueUtterance:
    """One speaker-tagged turn passed as context to text emotion analyzers."""

    speaker: Literal["student", "teacher"]
    text: str


@dataclass(frozen=True)
class EmotionCue:
    """Normalized emotion state paired with audit metadata and fallback reason."""

    state: EmotionState
    raw_label: str
    confidence: float
    source: str
    latency_ms: int
    fallback_reason: str | None = None


class SpeechRecognizer(Protocol):
    async def transcribe(self, audio: bytes, *, media_type: str, language: str) -> str: ...


class SpeechSynthesizer(Protocol):
    async def synthesize(self, text: str, *, language: str) -> SynthesizedSpeech: ...


class EmotionAnalyzer(Protocol):
    async def analyze(self, text: str, *, language: str = "en", history: tuple[DialogueUtterance, ...] = ()) -> EmotionState: ...
    async def analyze_cue(self, text: str, *, language: str = "en", history: tuple[DialogueUtterance, ...] = ()) -> EmotionCue: ...
