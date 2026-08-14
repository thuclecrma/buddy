"""Slash commands: the phrase list drives both dispatch and autocomplete."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .session import Session


@dataclass(frozen=True)
class Command:
    phrase: str
    help: str


COMMANDS: tuple[Command, ...] = (
    Command("/mode manual", "you drive the mouse yourself"),
    Command("/mode auto", "the tool drives the mouse (next phase)"),
    Command("/select screen", "pick which screen to capture"),
    Command("/listen", "start transcribing computer audio"),
    Command("/stop", "stop transcribing"),
    Command("/capture", "describe the selected screen and store it in context, this helps answer questions"),
    Command("/answer", "answer the question on the selected screen"),
    Command("/summarize", "key takeaways, questions and answers so far"),
    Command("/compact", "summarise stored context into one entry"),
    Command("/empty", "delete all stored context"),
    Command("/status", "show mode, screen, listening state and context size"),
    Command("/help", "list commands"),
    Command("/exit", "quit"),
)

PHRASES: tuple[str, ...] = tuple(command.phrase for command in COMMANDS)

AUTO_MODE_NOTICE = (
    "auto mode is not implemented yet — commands still behave as in manual mode"
)


def help_text() -> str:
    width = max(len(command.phrase) for command in COMMANDS)
    return "\n".join(f"  {command.phrase:<{width}}  {command.help}" for command in COMMANDS)


def _set_mode(session: Session, value: str) -> str:
    if value not in ("manual", "auto"):
        return "usage: /mode manual | /mode auto"
    session.store.mode = value  # type: ignore[assignment]
    return f"mode is {value}" + (f"\n{AUTO_MODE_NOTICE}" if value == "auto" else "")


def _select_screen(session: Session, ask: Callable[[str], str | None]) -> str:
    screens = session.screens()
    if not screens:
        return "no screens found"

    try:
        from sharepicker.ui import run_picker

        print("Opening the screen picker…")
        chosen = run_picker(screens_only=True)
    except Exception as exc:  # noqa: BLE001 - fall back to the text prompt without a display
        print(f"Picker unavailable ({exc}); falling back to a list.")
        return _select_screen_text(session, ask, screens)

    if chosen is None:
        return "screen selection cancelled"
    session.store.screen_id = chosen.source_id
    return f"selected {chosen.title}"


def _select_screen_text(session: Session, ask: Callable[[str], str | None], screens) -> str:
    print("Screens:")
    for screen in screens:
        print(f"  [{screen.source_id}] {screen.title}  {screen.width}x{screen.height}")

    if len(screens) == 1:
        session.store.screen_id = screens[0].source_id
        return f"selected {screens[0].title}"

    valid = {str(screen.source_id) for screen in screens}
    while True:
        choice = ask("screen id> ")
        if choice is None:
            return "screen selection cancelled"
        choice = choice.strip()
        if choice in valid:
            session.store.screen_id = int(choice)
            chosen = next(s for s in screens if s.source_id == int(choice))
            return f"selected {chosen.title}"
        print(f"Enter one of: {', '.join(sorted(valid))}")


def _status(session: Session) -> str:
    screen = session.screen()
    return "\n".join(
        [
            f"mode      : {session.mode or 'not set'}",
            f"screen    : {screen.title if screen else 'not selected'}",
            f"listening : {'yes' if session.listening else 'no'}",
            f"context   : {session.store.summary()}",
        ]
    )


def dispatch(
    session: Session,
    line: str,
    ask: Callable[[str], str | None],
    on_text: Callable[[str], None],
) -> tuple[str, bool]:
    """Run one command. Returns `(output, should_exit)`."""
    line = line.strip()
    if not line:
        return "", False
    if not line.startswith("/"):
        return "commands start with '/'. Try /help", False

    parts = line.split()
    head, rest = parts[0], parts[1:]

    if head == "/help":
        return help_text(), False
    if head == "/exit":
        return "", True
    if head == "/mode":
        if not rest:
            return f"mode is {session.mode or 'not set'}", False
        return _set_mode(session, rest[0]), False
    if head == "/select":
        if rest[:1] != ["screen"]:
            return "usage: /select screen", False
        return _select_screen(session, ask), False
    if head == "/status":
        return _status(session), False

    try:
        if head == "/listen":
            return session.start_listening(on_text), False
        if head == "/stop":
            return session.stop_listening(), False
        if head == "/capture":
            description, size = session.capture()
            return f"screen captured ({size // 1024} KB)\n\n{description}", False
        if head == "/answer":
            question, reply, size = session.answer()
            return f"screen captured ({size // 1024} KB)\n\nQuestion: {question}\n\n{reply}", False
        if head == "/compact":
            return session.compact(), False
        if head == "/summarize":
            return session.summarize(), False
        if head == "/empty":
            return session.empty(), False
    except RuntimeError as exc:
        return str(exc), False

    return f"unknown command {head}. Try /help", False
