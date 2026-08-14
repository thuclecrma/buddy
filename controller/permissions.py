"""Accessibility (synthetic input) permission handling."""

from __future__ import annotations

import subprocess

from ApplicationServices import (
    AXIsProcessTrusted,
    AXIsProcessTrustedWithOptions,
    kAXTrustedCheckOptionPrompt,
)

ACCESSIBILITY_HINT = (
    "Accessibility permission is required to post synthetic mouse events. Open System Settings > "
    "Privacy & Security > Accessibility, enable the app running this script (Terminal, iTerm or "
    "Visual Studio Code), then quit and reopen that app."
)


def ensure_accessibility_permission(prompt: bool = True) -> bool:
    """Return True if this process may post synthetic input, prompting once if needed."""
    if AXIsProcessTrusted():
        return True
    if prompt:
        AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
    return bool(AXIsProcessTrusted())


def open_accessibility_settings() -> None:
    subprocess.run(
        ["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"],
        check=False,
    )
