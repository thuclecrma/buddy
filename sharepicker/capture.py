"""Thumbnail capture for screens and windows."""

from __future__ import annotations

import subprocess
from typing import Any

import Quartz
from PIL import Image

from .sources import CaptureSource, HAS_SCK, _await_completion

try:
    from ScreenCaptureKit import SCContentFilter, SCScreenshotManager, SCStreamConfiguration
except ImportError:  # pragma: no cover - depends on the host macOS version
    SCContentFilter = SCScreenshotManager = SCStreamConfiguration = None


def ensure_screen_recording_permission(prompt: bool = True) -> bool:
    """Return True if this process may capture the screen, prompting the user once if needed."""
    if Quartz.CGPreflightScreenCaptureAccess():
        return True
    if prompt:
        # Triggers the system dialog the first time; afterwards the user must
        # grant access in System Settings > Privacy & Security > Screen Recording.
        Quartz.CGRequestScreenCaptureAccess()
    return bool(Quartz.CGPreflightScreenCaptureAccess())


def open_screen_recording_settings() -> None:
    """Open System Settings directly on the Screen Recording privacy pane."""
    subprocess.run(
        ["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"],
        check=False,
    )


def _fit(width: int, height: int, max_width: int, max_height: int) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        return max_width, max_height
    scale = min(max_width / width, max_height / height, 1.0)
    return max(2, int(width * scale)), max(2, int(height * scale))


def cgimage_to_pil(cgimage: Any) -> Image.Image:
    """Render a CGImage into a known RGBA layout and wrap it as a PIL image."""
    width = Quartz.CGImageGetWidth(cgimage)
    height = Quartz.CGImageGetHeight(cgimage)
    bytes_per_row = width * 4
    buffer = bytearray(bytes_per_row * height)
    context = Quartz.CGBitmapContextCreate(
        buffer,
        width,
        height,
        8,
        bytes_per_row,
        Quartz.CGColorSpaceCreateDeviceRGB(),
        Quartz.kCGImageAlphaPremultipliedLast | Quartz.kCGBitmapByteOrder32Big,
    )
    Quartz.CGContextDrawImage(context, Quartz.CGRectMake(0, 0, width, height), cgimage)
    return Image.frombuffer("RGBA", (width, height), bytes(buffer), "raw", "RGBA", 0, 1)


def _capture_sck(source: CaptureSource, width: int, height: int) -> Image.Image:
    if source.kind == "screen":
        content_filter = SCContentFilter.alloc().initWithDisplay_excludingWindows_(source.native, [])
    else:
        content_filter = SCContentFilter.alloc().initWithDesktopIndependentWindow_(source.native)

    config = SCStreamConfiguration.alloc().init()
    config.setWidth_(width)
    config.setHeight_(height)
    config.setShowsCursor_(False)
    config.setScalesToFit_(True)
    if source.kind == "window":
        config.setIgnoreShadowsSingleWindow_(True)

    cgimage = _await_completion(
        lambda handler: SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(
            content_filter, config, handler
        )
    )
    if cgimage is None:
        raise RuntimeError("ScreenCaptureKit returned no image.")
    return cgimage_to_pil(cgimage)


def _capture_quartz(source: CaptureSource) -> Image.Image:
    if source.kind == "screen":
        cgimage = Quartz.CGDisplayCreateImage(source.source_id)
    else:
        cgimage = Quartz.CGWindowListCreateImage(
            Quartz.CGRectNull,
            Quartz.kCGWindowListOptionIncludingWindow,
            source.source_id,
            Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution,
        )
    if cgimage is None:
        raise RuntimeError("CGWindowList capture returned no image.")
    return cgimage_to_pil(cgimage)


def capture_thumbnail(source: CaptureSource, max_width: int = 480, max_height: int = 300) -> Image.Image:
    """Capture `source` and return an RGB thumbnail that fits inside the given box."""
    width, height = _fit(source.width, source.height, max_width, max_height)

    if HAS_SCK and source.native is not None:
        image = _capture_sck(source, width, height)
    else:
        image = _capture_quartz(source)

    image.thumbnail((max_width, max_height), Image.LANCZOS)
    if image.mode == "RGBA":
        flattened = Image.new("RGB", image.size, (28, 28, 30))
        flattened.paste(image, mask=image.split()[3])
        return flattened
    return image.convert("RGB")
