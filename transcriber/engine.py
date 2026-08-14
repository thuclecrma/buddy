"""Local speech-to-text via faster-whisper (CTranslate2). No audio leaves the machine."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .capture import TARGET_SAMPLE_RATE

FASTER_WHISPER_HINT = (
    "faster-whisper is not installed. Run: pip install faster-whisper\n"
    "The model weights are downloaded once, then cached under ~/.cache/huggingface and used offline."
)


@dataclass
class EngineConfig:
    model: str = "small"
    # CTranslate2 has no Metal backend, so CPU int8 is the fast path on Apple Silicon.
    device: str = "cpu"
    compute_type: str = "int8"
    language: str | None = None
    beam_size: int = 1


class WhisperEngine:
    """Thin wrapper that turns a mono 16 kHz float32 array into text."""

    def __init__(self, config: EngineConfig | None = None) -> None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(FASTER_WHISPER_HINT) from exc

        self.config = config or EngineConfig()
        self._model = WhisperModel(
            self.config.model,
            device=self.config.device,
            compute_type=self.config.compute_type,
        )

    def transcribe(self, audio: np.ndarray) -> str:
        if audio.size < TARGET_SAMPLE_RATE // 4:
            return ""
        segments, _info = self._model.transcribe(
            audio.astype(np.float32, copy=False),
            language=self.config.language,
            beam_size=self.config.beam_size,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()
