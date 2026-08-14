"""Interactive prompt with inline command suggestions."""

from __future__ import annotations

import logging
import sys

from prompt_toolkit import PromptSession
from prompt_toolkit.auto_suggest import AutoSuggest, Suggestion
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.patch_stdout import patch_stdout

from .commands import PHRASES, dispatch, help_text
from .config import load_settings
from .session import Session
from .store import Store

PROMPT = "buddy> "


class CommandSuggest(AutoSuggest):
    """Ghost-text completion: '/se' suggests 'lect screen'."""

    def get_suggestion(self, buffer, document):
        text = document.text_before_cursor
        if not text.startswith("/"):
            return None
        for phrase in PHRASES:
            if phrase.startswith(text) and phrase != text:
                return Suggestion(phrase[len(text):])
        return None


class CommandCompleter(Completer):
    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        if not text.startswith("/"):
            return
        for phrase in PHRASES:
            if phrase.startswith(text):
                yield Completion(phrase, start_position=-len(text))


def _key_bindings() -> KeyBindings:
    bindings = KeyBindings()

    @bindings.add("tab")
    def _(event) -> None:
        buffer = event.current_buffer
        if buffer.suggestion:
            buffer.insert_text(buffer.suggestion.text)
        else:
            buffer.start_completion(select_first=False)

    return bindings


def _ensure_setup(session: Session, prompt, ask, emit) -> bool:
    """Force a mode and a screen choice on first run. False means the user quit."""
    while session.mode is None:
        emit("Choose a mode: /mode manual (you click) or /mode auto (the tool clicks).")
        line = prompt()
        if line is None:
            return False
        output, should_exit = dispatch(session, line, ask, emit)
        if should_exit:
            return False
        if output:
            emit(output)

    if session.screen() is None:
        emit("Pick the screen to work with.")
        output, _ = dispatch(session, "/select screen", ask, emit)
        emit(output)
    return True


def run_copilot() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    try:
        settings = load_settings()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2

    store = Store(settings.state_dir)
    session = Session(settings, store)
    prompt_session: PromptSession = PromptSession()

    def emit(message: str) -> None:
        if message:
            print(message)

    def read(message: str = PROMPT) -> str | None:
        try:
            return prompt_session.prompt(
                message,
                completer=CommandCompleter(),
                auto_suggest=CommandSuggest(),
                key_bindings=_key_bindings(),
                complete_while_typing=True,
            )
        except (EOFError, KeyboardInterrupt):
            return None

    def ask(message: str) -> str | None:
        try:
            return prompt_session.prompt(message)
        except (EOFError, KeyboardInterrupt):
            return None

    emit(f"buddy_agent copilot — vision: {settings.vision_model}, text: {settings.text_model}")
    if store.entries:
        emit(f"restored context: {store.summary()}")

    with patch_stdout():
        if not _ensure_setup(session, read, ask, emit):
            session.stop_listening()
            return 0

        emit(f"mode {session.mode}. Type /help for commands.")
        while True:
            line = read()
            if line is None:
                break
            output, should_exit = dispatch(session, line, ask, emit)
            emit(output)
            if should_exit:
                break

    session.stop_listening()
    emit("bye")
    return 0


__all__ = ["run_copilot", "help_text"]
