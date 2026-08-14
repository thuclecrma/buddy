"""Synthetic mouse control: click, scroll and drag on a screen or window."""

from .mouse import Mouse, MouseConfig, cursor_position
from .permissions import (
    ACCESSIBILITY_HINT,
    ensure_accessibility_permission,
    open_accessibility_settings,
)
from .targets import Rect, activate, bounds_of, find_source, resolve_point

__all__ = [
    "ACCESSIBILITY_HINT",
    "Mouse",
    "MouseConfig",
    "Rect",
    "activate",
    "bounds_of",
    "cursor_position",
    "ensure_accessibility_permission",
    "find_source",
    "open_accessibility_settings",
    "resolve_point",
]
