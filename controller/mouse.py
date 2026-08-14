"""Synthetic mouse input built on CGEvent.

All coordinates are global display points with a top-left origin, which is the
space CGEvent uses. Note this is *points*, not pixels: on a Retina display a
screenshot pixel is half a point, so scale before passing capture coordinates in.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

import Quartz

Button = Literal["left", "right", "middle"]

_BUTTONS: dict[str, tuple[int, int, int, int]] = {
    # name: (down, up, dragged, CGMouseButton)
    "left": (
        Quartz.kCGEventLeftMouseDown,
        Quartz.kCGEventLeftMouseUp,
        Quartz.kCGEventLeftMouseDragged,
        Quartz.kCGMouseButtonLeft,
    ),
    "right": (
        Quartz.kCGEventRightMouseDown,
        Quartz.kCGEventRightMouseUp,
        Quartz.kCGEventRightMouseDragged,
        Quartz.kCGMouseButtonRight,
    ),
    "middle": (
        Quartz.kCGEventOtherMouseDown,
        Quartz.kCGEventOtherMouseUp,
        Quartz.kCGEventOtherMouseDragged,
        Quartz.kCGMouseButtonCenter,
    ),
}


@dataclass
class MouseConfig:
    """Pacing knobs. Real UIs drop events that arrive faster than they can process."""

    step_delay_s: float = 0.008
    click_delay_s: float = 0.05
    settle_s: float = 0.12
    drag_steps: int = 40
    scroll_step_px: int = 40


def _post(event) -> None:
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def _mouse_event(event_type: int, x: float, y: float, button: int, click_state: int = 0):
    event = Quartz.CGEventCreateMouseEvent(None, event_type, Quartz.CGPointMake(x, y), button)
    if click_state:
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, click_state)
    return event


def cursor_position() -> tuple[float, float]:
    point = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return float(point.x), float(point.y)


def _ease(t: float) -> float:
    """Ease in/out so drags look like a hand, not a teleport."""
    return 2 * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 2) / 2


class Mouse:
    """Posts mouse events; `dry_run` logs the intent without touching the machine."""

    def __init__(self, config: MouseConfig | None = None, dry_run: bool = False) -> None:
        self.config = config or MouseConfig()
        self.dry_run = dry_run
        self.actions: list[str] = []

    def _record(self, description: str) -> None:
        self.actions.append(description)

    def move(self, x: float, y: float) -> None:
        self._record(f"move to ({x:.0f}, {y:.0f})")
        if self.dry_run:
            return
        _post(_mouse_event(Quartz.kCGEventMouseMoved, x, y, Quartz.kCGMouseButtonLeft))
        time.sleep(self.config.step_delay_s)

    def click(self, x: float, y: float, button: Button = "left", clicks: int = 1) -> None:
        self._record(f"{button} click x{clicks} at ({x:.0f}, {y:.0f})")
        if self.dry_run:
            return
        down, up, _drag, code = _BUTTONS[button]
        self.move(x, y)
        time.sleep(self.config.settle_s)
        for index in range(1, clicks + 1):
            _post(_mouse_event(down, x, y, code, click_state=index))
            time.sleep(self.config.click_delay_s)
            _post(_mouse_event(up, x, y, code, click_state=index))
            time.sleep(self.config.click_delay_s)

    def drag(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        button: Button = "left",
        duration_s: float = 0.6,
    ) -> None:
        self._record(
            f"{button} drag ({start[0]:.0f}, {start[1]:.0f}) -> ({end[0]:.0f}, {end[1]:.0f})"
        )
        if self.dry_run:
            return
        down, up, dragged, code = _BUTTONS[button]
        steps = max(2, self.config.drag_steps)
        pause = max(duration_s / steps, self.config.step_delay_s)

        self.move(*start)
        time.sleep(self.config.settle_s)
        _post(_mouse_event(down, start[0], start[1], code, click_state=1))
        # Drop targets only register a drag after they see intermediate movement.
        time.sleep(self.config.settle_s)
        for step in range(1, steps + 1):
            progress = _ease(step / steps)
            x = start[0] + (end[0] - start[0]) * progress
            y = start[1] + (end[1] - start[1]) * progress
            _post(_mouse_event(dragged, x, y, code, click_state=1))
            time.sleep(pause)
        time.sleep(self.config.settle_s)
        _post(_mouse_event(up, end[0], end[1], code, click_state=1))

    def scroll(self, x: float, y: float, dy: int, dx: int = 0) -> None:
        """Scroll at (x, y). Positive `dy` scrolls up, negative scrolls down."""
        self._record(f"scroll dy={dy} dx={dx} at ({x:.0f}, {y:.0f})")
        if self.dry_run:
            return
        self.move(x, y)
        time.sleep(self.config.settle_s)
        step = max(1, self.config.scroll_step_px)
        remaining_y, remaining_x = dy, dx
        while remaining_y or remaining_x:
            chunk_y = max(-step, min(step, remaining_y))
            chunk_x = max(-step, min(step, remaining_x))
            event = Quartz.CGEventCreateScrollWheelEvent(
                None, Quartz.kCGScrollEventUnitPixel, 2, chunk_y, chunk_x
            )
            _post(event)
            remaining_y -= chunk_y
            remaining_x -= chunk_x
            time.sleep(self.config.step_delay_s)
