"""Zoom-style share picker: enumerate screens/windows and render their thumbnails."""

from .sources import CaptureSource, list_sources, list_screens, list_windows
from .capture import capture_thumbnail, ensure_screen_recording_permission

__all__ = [
    "CaptureSource",
    "list_sources",
    "list_screens",
    "list_windows",
    "capture_thumbnail",
    "ensure_screen_recording_permission",
]
