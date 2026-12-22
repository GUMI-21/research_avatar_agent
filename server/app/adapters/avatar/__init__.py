"""Optional presentation-module boundaries and independent emotion adapters."""

from app.adapters.avatar.emotion import (
    EmoBertaEmotionAnalyzer, HeuristicEmotionAnalyzer, NeutralEmotionAnalyzer,
    build_emotion_analyzer, format_speaker_context, map_raw_emotion_to_state,
)
from app.adapters.avatar.ports import (
    DialogueUtterance, EmotionAnalyzer, EmotionCue,
    SpeechRecognizer, SpeechSynthesizer, SynthesizedSpeech,
)

__all__ = [
    "DialogueUtterance", "EmoBertaEmotionAnalyzer", "EmotionAnalyzer", "EmotionCue",
    "HeuristicEmotionAnalyzer", "NeutralEmotionAnalyzer", "SpeechRecognizer",
    "SpeechSynthesizer", "SynthesizedSpeech", "build_emotion_analyzer",
    "format_speaker_context", "map_raw_emotion_to_state",
]
