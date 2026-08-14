"""Enumeration of shareable capture sources (screens and application windows).

Uses ScreenCaptureKit when available (macOS 12.3+) and falls back to the
legacy CGWindowList APIs otherwise.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

import Quartz

try:  # ScreenCaptureKit is the modern, non-deprecated path.
    from ScreenCaptureKit import SCShareableContent

    HAS_SCK = True
except ImportError:  # pragma: no cover - depends on the host macOS version
    SCShareableContent = None
    HAS_SCK = False


SourceKind = Literal["screen", "window"]

# Windows smaller than this are almost always toolbars/shadows, not real content.
MIN_WINDOW_SIZE = 96

SCREEN_RECORDING_HINT = (
    "Screen Recording permission is required. Open System Settings > Privacy & Security > "
    "Screen Recording, enable the app running this script (Terminal, iTerm or Visual Studio Code), "
    "then quit and reopen that app."
)


@dataclass
class CaptureSource:
    """A single entry in the picker: one display or one window."""

    kind: SourceKind
    source_id: int
    title: str
    app_name: str
    width: int
    height: int
    # Top-left origin in global display points, matching the CGEvent coordinate space.
    x: int = 0
    y: int = 0
    pid: int = 0
    native: Any = field(default=None, repr=False)

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.source_id}"

    @property
    def display_name(self) -> str:
        if self.kind == "screen":
            return self.title
        if self.title and self.title != self.app_name:
            return f"{self.app_name} — {self.title}"
        return self.app_name

    @property
    def aspect_ratio(self) -> float:
        if self.height <= 0:
            return 16 / 9
        return self.width / self.height


def _await_completion(call: Callable[[Callable[[Any, Any], None]], None], timeout: float = 10.0):
    """Run an ObjC API that takes a `(result, error)` completion handler, synchronously."""
    done = threading.Event()
    box: dict[str, Any] = {"result": None, "error": None}

    def handler(result, error):
        box["result"] = result
        box["error"] = error
        done.set()

    call(handler)
    if not done.wait(timeout):
        raise TimeoutError("Timed out waiting for ScreenCaptureKit to respond.")
    if box["error"] is not None:
        message = str(box["error"].localizedDescription())
        if "TCC" in message or "declined" in message.lower():
            raise PermissionError(SCREEN_RECORDING_HINT)
        raise RuntimeError(message)
    return box["result"]


def _shareable_content():
    return _await_completion(
        lambda handler: SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            True, True, handler
        )
    )


def _screens_sck(content) -> list[CaptureSource]:
    screens: list[CaptureSource] = []
    for index, display in enumerate(content.displays(), start=1):
        frame = display.frame()
        screens.append(
            CaptureSource(
                kind="screen",
                source_id=int(display.displayID()),
                title=f"Screen {index}" if len(content.displays()) > 1 else "Entire Screen",
                app_name="Display",
                width=int(display.width()),
                height=int(display.height()),
                x=int(frame.origin.x),
                y=int(frame.origin.y),
                native=display,
            )
        )
    return screens


def _windows_sck(content, exclude_pids: set[int]) -> list[CaptureSource]:
    windows: list[CaptureSource] = []
    for window in content.windows():
        if window.windowLayer() != 0 or not window.isOnScreen():
            continue
        frame = window.frame()
        width, height = int(frame.size.width), int(frame.size.height)
        if width < MIN_WINDOW_SIZE or height < MIN_WINDOW_SIZE:
            continue
        app = window.owningApplication()
        if app is None or int(app.processID()) in exclude_pids:
            continue
        windows.append(
            CaptureSource(
                kind="window",
                source_id=int(window.windowID()),
                title=window.title() or "",
                app_name=app.applicationName() or "Unknown",
                width=width,
                height=height,
                x=int(frame.origin.x),
                y=int(frame.origin.y),
                pid=int(app.processID()),
                native=window,
            )
        )
    windows.sort(key=lambda s: (s.app_name.lower(), s.title.lower()))
    return windows


def _screens_quartz() -> list[CaptureSource]:
    err, display_ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
    if err:
        return []
    screens: list[CaptureSource] = []
    for index, display_id in enumerate(display_ids[:count], start=1):
        bounds = Quartz.CGDisplayBounds(display_id)
        screens.append(
            CaptureSource(
                kind="screen",
                source_id=int(display_id),
                title=f"Screen {index}" if count > 1 else "Entire Screen",
                app_name="Display",
                width=int(Quartz.CGDisplayPixelsWide(display_id)),
                height=int(Quartz.CGDisplayPixelsHigh(display_id)),
                x=int(bounds.origin.x),
                y=int(bounds.origin.y),
            )
        )
    return screens


def _windows_quartz(exclude_pids: set[int]) -> list[CaptureSource]:
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    info = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []
    windows: list[CaptureSource] = []
    for entry in info:
        if entry.get("kCGWindowLayer", 0) != 0:
            continue
        pid = int(entry.get("kCGWindowOwnerPID", 0))
        if pid in exclude_pids:
            continue
        bounds = entry.get("kCGWindowBounds", {})
        width, height = int(bounds.get("Width", 0)), int(bounds.get("Height", 0))
        if width < MIN_WINDOW_SIZE or height < MIN_WINDOW_SIZE:
            continue
        windows.append(
            CaptureSource(
                kind="window",
                source_id=int(entry.get("kCGWindowNumber", 0)),
                title=entry.get("kCGWindowName") or "",
                app_name=entry.get("kCGWindowOwnerName") or "Unknown",
                width=width,
                height=height,
                x=int(bounds.get("X", 0)),
                y=int(bounds.get("Y", 0)),
                pid=pid,
            )
        )
    windows.sort(key=lambda s: (s.app_name.lower(), s.title.lower()))
    return windows


def list_sources(exclude_pids: set[int] | None = None) -> tuple[list[CaptureSource], list[CaptureSource]]:
    """Return `(screens, windows)` currently available for sharing."""
    exclude_pids = exclude_pids or set()
    if HAS_SCK:
        content = _shareable_content()
        return _screens_sck(content), _windows_sck(content, exclude_pids)
    return _screens_quartz(), _windows_quartz(exclude_pids)


def list_screens() -> list[CaptureSource]:
    return list_sources()[0]


def list_windows(exclude_pids: set[int] | None = None) -> list[CaptureSource]:
    return list_sources(exclude_pids)[1]
