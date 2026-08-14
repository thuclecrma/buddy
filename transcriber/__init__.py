"""Local system-audio transcription: capture computer audio and log the text live."""

from .devices import (
    SYSTEM_AUDIO_HINT,
    AudioDevice,
    find_loopback_device,
    list_input_devices,
    resolve_device,
)
from .engine import EngineConfig, WhisperEngine
from .live import LiveTranscriber, Utterance, transcript_writer

__all__ = [
    "AudioDevice",
    "EngineConfig",
    "LiveTranscriber",
    "SYSTEM_AUDIO_HINT",
    "Utterance",
    "WhisperEngine",
    "find_loopback_device",
    "list_input_devices",
    "resolve_device",
    "transcript_writer",
]
