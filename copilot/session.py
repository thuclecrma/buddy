"""Session state and the actions behind each command."""

from __future__ import annotations

import subprocess
import threading

from sharepicker.sources import CaptureSource

from .brain import Brain
from .config import Settings
from .store import Mode, Store
from .vision import capture_jpeg, find_screen, list_screens, to_data_url

START_SOUND = "/System/Library/Sounds/Glass.aiff"
STOP_SOUND = "/System/Library/Sounds/Bottle.aiff"


def play(sound: str) -> None:
    subprocess.Popen(["afplay", sound], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Session:
    def __init__(self, settings: Settings, store: Store) -> None:
        self.settings = settings
        self.store = store
        self._brain: Brain | None = None
        self._transcriber = None
        self._listen_thread: threading.Thread | None = None

    # ---------------------------------------------------------------- setup

    @property
    def brain(self) -> Brain:
        if self._brain is None:
            self._brain = Brain(self.settings)
        return self._brain

    @property
    def mode(self) -> Mode | None:
        return self.store.mode

    @property
    def listening(self) -> bool:
        return self._listen_thread is not None and self._listen_thread.is_alive()

    def screens(self) -> list[CaptureSource]:
        return list_screens()

    def screen(self) -> CaptureSource | None:
        if self.store.screen_id is None:
            return None
        return find_screen(self.store.screen_id)

    def require_screen(self) -> CaptureSource:
        screen = self.screen()
        if screen is None:
            raise RuntimeError("No screen selected. Use /select screen.")
        return screen

    # -------------------------------------------------------------- listen

    def start_listening(self, on_text) -> str:
        if self.listening:
            return "already listening"

        from transcriber import EngineConfig, LiveTranscriber, resolve_device
        from transcriber.live import Utterance

        try:
            device = resolve_device(None)
        except RuntimeError:
            device = resolve_device("default")

        def handle(utterance: "Utterance") -> None:
            self.store.add("transcript", utterance.text)
            on_text(utterance.text)

        config = EngineConfig(model=self.settings.whisper_model)
        self._transcriber = LiveTranscriber(device, config, handle)
        self._listen_thread = threading.Thread(target=self._transcriber.run, daemon=True)
        play(START_SOUND)
        self._listen_thread.start()
        return f"listening on {device.display_name} (loading the local model may take a few seconds)"

    def stop_listening(self) -> str:
        if not self.listening:
            return "not listening"
        self._transcriber.stop()
        self._listen_thread.join(timeout=30)
        self._transcriber = None
        self._listen_thread = None
        play(STOP_SOUND)
        return "stopped listening"

    # -------------------------------------------------------------- vision

    def capture(self) -> tuple[str, int]:
        screen = self.require_screen()
        jpeg = capture_jpeg(screen)
        description = self.brain.describe_screen(to_data_url(jpeg))
        self.store.add("screen", description)
        return description, len(jpeg)

    def answer(self) -> tuple[str, str, int]:
        screen = self.require_screen()
        jpeg = capture_jpeg(screen)
        question = self.brain.read_question(to_data_url(jpeg))
        reply = self.brain.answer(question, self.store.as_prompt())
        self.store.add("screen", question)
        self.store.add("answer", reply)
        return question, reply, len(jpeg)

    # ------------------------------------------------------------- context

    def compact(self) -> str:
        if not self.store.entries:
            return "context is already empty"
        summary = self.brain.compact(self.store.as_prompt())
        before = len(self.store.entries)
        self.store.replace("summary", summary)
        return f"compacted {before} entries into 1 summary"

    def summarize(self) -> str:
        if not self.store.entries:
            return "nothing to summarise yet"
        return self.brain.summarize(self.store.as_prompt())

    def empty(self) -> str:
        self.store.clear()
        return "context cleared"
