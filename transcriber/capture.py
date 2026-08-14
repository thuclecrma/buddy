"""Live audio capture and utterance segmentation.

Audio arrives on the PortAudio callback thread, is queued untouched, and is
downmixed/resampled to the 16 kHz mono float32 that Whisper expects on the
consumer side so the callback never blocks.
"""

from __future__ import annotations

import queue
from collections import deque
from dataclasses import dataclass
from typing import Iterator

import numpy as np
import sounddevice as sd

from .devices import AudioDevice

TARGET_SAMPLE_RATE = 16_000


def _downmix(block: np.ndarray) -> np.ndarray:
    if block.ndim == 1:
        return block.astype(np.float32, copy=False)
    return block.mean(axis=1).astype(np.float32)


def _resample(data: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Linear resample, with a box low-pass first so downsampling does not alias."""
    if src_rate == dst_rate or data.size == 0:
        return data
    if src_rate > dst_rate:
        taps = max(1, int(src_rate // dst_rate))
        if taps > 1:
            kernel = np.ones(taps, dtype=np.float32) / taps
            data = np.convolve(data, kernel, mode="same").astype(np.float32)
    count = int(round(data.size * dst_rate / src_rate))
    if count <= 0:
        return np.empty(0, dtype=np.float32)
    positions = np.linspace(0, data.size - 1, count, dtype=np.float32)
    return np.interp(positions, np.arange(data.size, dtype=np.float32), data).astype(np.float32)


class AudioCapture:
    """Context manager yielding 16 kHz mono float32 chunks from an input device."""

    def __init__(self, device: AudioDevice, blocksize_ms: int = 100) -> None:
        self.device = device
        self.samplerate = int(device.default_samplerate)
        self.channels = min(device.channels, 2)
        self.blocksize = max(1, int(self.samplerate * blocksize_ms / 1000))
        self._queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=256)
        self._stream: sd.InputStream | None = None
        self.dropped_blocks = 0

    def _callback(self, indata, _frames, _time, _status) -> None:
        try:
            self._queue.put_nowait(indata.copy())
        except queue.Full:
            self.dropped_blocks += 1

    def __enter__(self) -> "AudioCapture":
        self._stream = sd.InputStream(
            device=self.device.index,
            channels=self.channels,
            samplerate=self.samplerate,
            blocksize=self.blocksize,
            dtype="float32",
            callback=self._callback,
        )
        self._stream.start()
        return self

    def __exit__(self, *_exc) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def chunks(self, timeout: float = 0.5) -> Iterator[np.ndarray]:
        """Yield mono 16 kHz chunks forever; yields an empty array when idle."""
        while True:
            try:
                block = self._queue.get(timeout=timeout)
            except queue.Empty:
                yield np.empty(0, dtype=np.float32)
                continue
            yield _resample(_downmix(block), self.samplerate, TARGET_SAMPLE_RATE)


@dataclass
class SegmenterConfig:
    sample_rate: int = TARGET_SAMPLE_RATE
    frame_ms: int = 30
    silence_hold_s: float = 0.7
    min_speech_s: float = 0.4
    max_segment_s: float = 10.0
    preroll_s: float = 0.3
    # 0 keeps the threshold adaptive; any other value pins it.
    silence_threshold: float = 0.0
    noise_window_s: float = 3.0
    noise_multiplier: float = 3.5
    min_threshold: float = 0.005
    max_threshold: float = 0.05


class SpeechSegmenter:
    """Splits a continuous stream into utterances using frame energy plus a hangover.

    The threshold tracks a low percentile of recent frame energy so it follows
    the noise floor, and is clamped so continuous loud speech can never push the
    threshold above itself.
    """

    def __init__(self, config: SegmenterConfig | None = None) -> None:
        self.config = config or SegmenterConfig()
        self._frame = int(self.config.sample_rate * self.config.frame_ms / 1000)
        self._preroll_frames = max(1, int(self.config.preroll_s * 1000 / self.config.frame_ms))
        self._hold_frames = max(1, int(self.config.silence_hold_s * 1000 / self.config.frame_ms))
        self._max_frames = max(1, int(self.config.max_segment_s * 1000 / self.config.frame_ms))
        self._min_frames = max(1, int(self.config.min_speech_s * 1000 / self.config.frame_ms))

        self._tail = np.empty(0, dtype=np.float32)
        self._preroll: list[np.ndarray] = []
        self._segment: list[np.ndarray] = []
        self._silence_run = 0
        self._recent_rms: deque[float] = deque(
            maxlen=max(10, int(self.config.noise_window_s * 1000 / self.config.frame_ms))
        )
        self.threshold = self.config.silence_threshold or self.config.min_threshold

    def _update_threshold(self, rms: float) -> None:
        if self.config.silence_threshold > 0:
            return
        self._recent_rms.append(rms)
        if len(self._recent_rms) < 10:
            return
        floor = float(np.percentile(self._recent_rms, 10))
        self.threshold = float(
            np.clip(floor * self.config.noise_multiplier, self.config.min_threshold, self.config.max_threshold)
        )

    def push(self, chunk: np.ndarray) -> list[np.ndarray]:
        """Feed audio in; return any utterances that completed with this chunk."""
        if chunk.size:
            self._tail = np.concatenate((self._tail, chunk)) if self._tail.size else chunk

        finished: list[np.ndarray] = []
        while self._tail.size >= self._frame:
            frame, self._tail = self._tail[: self._frame], self._tail[self._frame :]
            rms = float(np.sqrt(np.mean(np.square(frame))))
            self._update_threshold(rms)

            speaking = rms > self.threshold
            if not self._segment:
                if speaking:
                    self._segment = [*self._preroll, frame]
                    self._preroll.clear()
                    self._silence_run = 0
                else:
                    self._preroll.append(frame)
                    if len(self._preroll) > self._preroll_frames:
                        self._preroll.pop(0)
                continue

            self._segment.append(frame)
            self._silence_run = 0 if speaking else self._silence_run + 1
            if self._silence_run >= self._hold_frames or len(self._segment) >= self._max_frames:
                segment = self._close()
                if segment is not None:
                    finished.append(segment)
        return finished

    def _close(self) -> np.ndarray | None:
        frames, self._segment = self._segment, []
        self._silence_run = 0
        self._preroll.clear()
        if len(frames) < self._min_frames:
            return None
        return np.concatenate(frames)

    def flush(self) -> np.ndarray | None:
        """Close the in-progress utterance, e.g. when the user stops the session."""
        return self._close() if self._segment else None
