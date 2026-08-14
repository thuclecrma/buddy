"""Aiming input at a screen or window: live geometry, focus, coordinate spaces."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import Quartz

from sharepicker.sources import CaptureSource, list_sources

CoordinateSpace = Literal["screen", "window", "fraction"]


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.width / 2, self.y + self.height / 2

    def contains(self, x: float, y: float) -> bool:
        return self.x <= x <= self.x + self.width and self.y <= y <= self.y + self.height


def live_window_bounds(window_id: int) -> Rect | None:
    """Re-read a window's frame, since it may have moved since it was enumerated."""
    info = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionIncludingWindow, window_id
    ) or []
    for entry in info:
        if int(entry.get("kCGWindowNumber", -1)) != window_id:
            continue
        bounds = entry.get("kCGWindowBounds", {})
        return Rect(
            float(bounds.get("X", 0)),
            float(bounds.get("Y", 0)),
            float(bounds.get("Width", 0)),
            float(bounds.get("Height", 0)),
        )
    return None


def bounds_of(source: CaptureSource) -> Rect:
    if source.kind == "window":
        live = live_window_bounds(source.source_id)
        if live is not None:
            return live
    return Rect(float(source.x), float(source.y), float(source.width), float(source.height))


def find_source(spec: str) -> CaptureSource:
    """Resolve a window/screen by numeric id, or by case-insensitive name substring."""
    screens, windows = list_sources()
    candidates = windows + screens
    if spec.isdigit():
        wanted = int(spec)
        match = next((s for s in candidates if s.source_id == wanted), None)
        if match is None:
            raise RuntimeError(f"No screen or window with id {wanted}.")
        return match

    needle = spec.lower()
    matches = [s for s in candidates if needle in s.display_name.lower()]
    if not matches:
        raise RuntimeError(f"No screen or window matching {spec!r}.")
    return matches[0]


def activate(source: CaptureSource) -> bool:
    """Bring the owning app to the front so it receives the events."""
    if source.kind != "window" or not source.pid:
        return False
    from AppKit import NSApplicationActivateIgnoringOtherApps, NSRunningApplication

    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(source.pid)
    if app is None:
        return False
    return bool(app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps))


def resolve_point(
    x: float,
    y: float,
    space: CoordinateSpace = "screen",
    source: CaptureSource | None = None,
) -> tuple[float, float]:
    """Convert a point in `space` into global display points."""
    if space == "screen":
        return float(x), float(y)
    if source is None:
        raise RuntimeError(f"--space {space} needs a --target window or screen.")

    rect = bounds_of(source)
    if space == "window":
        return rect.x + float(x), rect.y + float(y)
    if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
        raise RuntimeError(f"--space fraction expects values in 0..1, got ({x}, {y}).")
    return rect.x + rect.width * float(x), rect.y + rect.height * float(y)
