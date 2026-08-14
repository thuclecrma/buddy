"""Screen capture, compressed to fit the model's image budget."""

from __future__ import annotations

import base64
from io import BytesIO

from PIL import Image

from sharepicker.capture import capture_thumbnail
from sharepicker.sources import CaptureSource, list_sources

MAX_IMAGE_BYTES = 1_000_000
_QUALITIES = (85, 70, 55, 40, 30)


def list_screens() -> list[CaptureSource]:
    return list_sources()[0]


def find_screen(screen_id: int) -> CaptureSource | None:
    return next((s for s in list_screens() if s.source_id == screen_id), None)


def capture_jpeg(
    source: CaptureSource,
    max_bytes: int = MAX_IMAGE_BYTES,
    max_width: int = 1920,
    max_height: int = 1200,
) -> bytes:
    """Capture `source` as JPEG, shrinking quality then size until it fits `max_bytes`."""
    image = capture_thumbnail(source, max_width=max_width, max_height=max_height)

    for _attempt in range(4):
        for quality in _QUALITIES:
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=quality, optimize=True)
            if buffer.tell() <= max_bytes:
                return buffer.getvalue()
        image = image.resize((max(320, image.width // 2), max(200, image.height // 2)), Image.LANCZOS)

    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=25, optimize=True)
    return buffer.getvalue()


def to_data_url(jpeg: bytes) -> str:
    return f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode('ascii')}"
