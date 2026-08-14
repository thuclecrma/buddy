"""Glue: capture system audio, segment it, transcribe locally and log each line live."""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, TextIO

import numpy as np

from .capture import TARGET_SAMPLE_RATE, AudioCapture, SpeechSegmenter
from .devices import AudioDevice
from .engine import EngineConfig, WhisperEngine

log = logging.getLogger("transcriber")


@dataclass
class Utterance:
    started_at: datetime
    duration_s: float
    text: str


class LiveTranscriber:
    """Runs capture on the audio thread and Whisper on a worker thread.

    Decoding is slower than real time on short bursts, so utterances are handed
    over through a queue instead of blocking the capture loop.
    """

    def __init__(
        self,
        device: AudioDevice,
        engine_config: EngineConfig | None = None,
        on_utterance: Callable[[Utterance], None] | None = None,
    ) -> None:
        self.device = device
        self.engine_config = engine_config or EngineConfig()
        self.on_utterance = on_utterance or _log_utterance
        self._jobs: queue.Queue[tuple[datetime, np.ndarray] | None] = queue.Queue()
        self._stop = threading.Event()

    def _worker(self, engine: WhisperEngine) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                return
            started_at, audio = job
            try:
                text = engine.transcribe(audio)
            except Exception as exc:  # noqa: BLE001 - one bad segment must not kill the session
                log.error("transcription failed: %s", exc)
                continue
            if text:
                self.on_utterance(Utterance(started_at, audio.size / TARGET_SAMPLE_RATE, text))

    def run(self) -> None:
        log.info("loading local model %r (%s/%s)...", self.engine_config.model,
                 self.engine_config.device, self.engine_config.compute_type)
        engine = WhisperEngine(self.engine_config)
        worker = threading.Thread(target=self._worker, args=(engine,), daemon=True)
        worker.start()

        segmenter = SpeechSegmenter()
        capture = AudioCapture(self.device)
        log.info("listening on %r — press Ctrl+C to stop", self.device.display_name)
        try:
            with capture:
                for chunk in capture.chunks():
                    if self._stop.is_set():
                        break
                    started_at = datetime.now()
                    for segment in segmenter.push(chunk):
                        self._jobs.put((started_at, segment))
        except KeyboardInterrupt:
            log.info("stopping...")
        finally:
            tail = segmenter.flush()
            if tail is not None:
                self._jobs.put((datetime.now(), tail))
            self._jobs.put(None)
            worker.join(timeout=30)
            if capture.dropped_blocks:
                log.warning("dropped %d audio blocks (transcription fell behind)", capture.dropped_blocks)

    def stop(self) -> None:
        self._stop.set()


def _log_utterance(utterance: Utterance) -> None:
    log.info("%s", utterance.text)


def transcript_writer(stream: TextIO) -> Callable[[Utterance], None]:
    """Log each utterance and also append it to `stream` as a timestamped line."""

    def write(utterance: Utterance) -> None:
        _log_utterance(utterance)
        stream.write(f"[{utterance.started_at:%H:%M:%S}] {utterance.text}\n")
        stream.flush()

    return write
