"""Environment-backed configuration for the copilot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

MISSING_KEY_HINT = (
    "OPENAI_API_KEY is not set. Copy .env.example to .env and fill it in:\n"
    "  cp .env.example .env"
)


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str | None
    vision_model: str
    text_model: str
    whisper_model: str
    state_dir: Path


def load_settings() -> Settings:
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(MISSING_KEY_HINT)

    state_dir = Path(os.getenv("BUDDY_AGENT_HOME", "~/.buddy_agent")).expanduser()
    state_dir.mkdir(parents=True, exist_ok=True)

    return Settings(
        api_key=api_key,
        base_url=os.getenv("OPENAI_BASE_URL") or None,
        vision_model=os.getenv("OPENAI_VISION_MODEL", "gpt-4o-mini"),
        text_model=os.getenv("OPENAI_TEXT_MODEL", "gpt-4o"),
        whisper_model=os.getenv("WHISPER_MODEL", "small"),
        state_dir=state_dir,
    )
