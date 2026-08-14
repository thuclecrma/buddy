"""Persistence: mode and screen choice in settings.json, context in context.json."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

Mode = Literal["manual", "auto"]
EntryKind = Literal["transcript", "screen", "answer", "summary"]

# Keeps the prompt well inside model limits without needing a tokenizer.
MAX_CONTEXT_CHARS = 12_000


@dataclass
class ContextEntry:
    kind: EntryKind
    text: str
    at: str

    def as_line(self) -> str:
        label = {
            "transcript": "HEARD",
            "screen": "SCREEN",
            "answer": "ANSWER",
            "summary": "SUMMARY",
        }[self.kind]
        return f"[{self.at}] {label}: {self.text}"


def _read_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return fallback


class Store:
    """Reads and writes on every change so a crash never loses context."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._settings_path = directory / "settings.json"
        self._context_path = directory / "context.json"

        settings = _read_json(self._settings_path, {})
        self._mode: Mode | None = settings.get("mode")
        self._screen_id: int | None = settings.get("screen_id")
        self.entries: list[ContextEntry] = [
            ContextEntry(**entry) for entry in _read_json(self._context_path, [])
        ]

    # ------------------------------------------------------------- settings

    @property
    def mode(self) -> Mode | None:
        return self._mode

    @mode.setter
    def mode(self, value: Mode) -> None:
        self._mode = value
        self._save_settings()

    @property
    def screen_id(self) -> int | None:
        return self._screen_id

    @screen_id.setter
    def screen_id(self, value: int | None) -> None:
        self._screen_id = value
        self._save_settings()

    def _save_settings(self) -> None:
        payload = {"mode": self._mode, "screen_id": self._screen_id}
        self._settings_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # -------------------------------------------------------------- context

    def add(self, kind: EntryKind, text: str) -> ContextEntry:
        entry = ContextEntry(kind=kind, text=text.strip(), at=datetime.now().strftime("%H:%M:%S"))
        self.entries.append(entry)
        self._save_context()
        return entry

    def replace(self, kind: EntryKind, text: str) -> None:
        """Swap the whole history for a single entry, used by /compact."""
        self.entries = [ContextEntry(kind=kind, text=text.strip(), at=datetime.now().strftime("%H:%M:%S"))]
        self._save_context()

    def clear(self) -> None:
        self.entries = []
        self._save_context()

    def _save_context(self) -> None:
        payload = [asdict(entry) for entry in self.entries]
        self._context_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def as_prompt(self, max_chars: int = MAX_CONTEXT_CHARS) -> str:
        """Render the most recent entries, oldest first, within a character budget."""
        lines: list[str] = []
        total = 0
        for entry in reversed(self.entries):
            line = entry.as_line()
            if total + len(line) > max_chars:
                break
            lines.append(line)
            total += len(line)
        return "\n".join(reversed(lines))

    def summary(self) -> str:
        if not self.entries:
            return "context is empty"
        counts: dict[str, int] = {}
        for entry in self.entries:
            counts[entry.kind] = counts.get(entry.kind, 0) + 1
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(counts.items()))
        return f"{len(self.entries)} entries ({detail})"
