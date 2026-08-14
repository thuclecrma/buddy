"""Audio input device discovery, with a bias towards system-audio loopback devices."""

from __future__ import annotations

from dataclasses import dataclass

try:
    import sounddevice as sd
except OSError as exc:  # pragma: no cover - PortAudio missing on the host
    raise RuntimeError("PortAudio is not installed. Run: brew install portaudio") from exc


# macOS has no built-in loopback device; these are the common virtual drivers.
LOOPBACK_HINTS = (
    "blackhole",
    "loopback",
    "soundflower",
    "vb-cable",
    "existential audio",
    "aggregate",
    "multi-output",
)

SYSTEM_AUDIO_HINT = (
    "No system-audio loopback device found. macOS cannot record what the speakers play "
    "without one.\n"
    "  1. brew install blackhole-2ch\n"
    "  2. Open 'Audio MIDI Setup' and create a Multi-Output Device combining your speakers "
    "and BlackHole 2ch.\n"
    "  3. Select that Multi-Output Device as the system output, then run with "
    "--audio-device 'BlackHole'.\n"
    "Meanwhile you can pass --audio-device default to transcribe the microphone instead."
)

MICROPHONE_HINT = (
    "Microphone permission is required. Open System Settings > Privacy & Security > Microphone "
    "and enable the app running this script (Terminal, iTerm or Visual Studio Code)."
)


@dataclass(frozen=True)
class AudioDevice:
    index: int
    name: str
    channels: int
    default_samplerate: float

    @property
    def is_loopback(self) -> bool:
        lowered = self.name.lower()
        return any(hint in lowered for hint in LOOPBACK_HINTS)

    @property
    def display_name(self) -> str:
        return f"{self.name}{' (loopback)' if self.is_loopback else ''}"


def list_input_devices() -> list[AudioDevice]:
    """Return every device that can be opened for input."""
    devices: list[AudioDevice] = []
    for index, info in enumerate(sd.query_devices()):
        channels = int(info["max_input_channels"])
        if channels <= 0:
            continue
        devices.append(
            AudioDevice(
                index=index,
                name=str(info["name"]),
                channels=channels,
                default_samplerate=float(info["default_samplerate"]) or 48000.0,
            )
        )
    return devices


def find_loopback_device() -> AudioDevice | None:
    """Return the first virtual device that carries system audio, if one is installed."""
    for device in list_input_devices():
        if device.is_loopback:
            return device
    return None


def default_input_device() -> AudioDevice | None:
    try:
        index = sd.default.device[0]
    except (TypeError, IndexError):
        index = None
    if index is None or index < 0:
        return None
    return next((d for d in list_input_devices() if d.index == index), None)


def resolve_device(spec: str | int | None) -> AudioDevice:
    """Resolve a CLI `--audio-device` value into a concrete device.

    `None` auto-selects a loopback device, `"default"` uses the system input,
    otherwise the value is matched by index or by case-insensitive name substring.
    """
    devices = list_input_devices()
    if not devices:
        raise RuntimeError("No audio input devices are available.")

    if spec is None:
        device = find_loopback_device()
        if device is None:
            raise RuntimeError(SYSTEM_AUDIO_HINT)
        return device

    if isinstance(spec, str) and spec.lower() == "default":
        return default_input_device() or devices[0]

    if isinstance(spec, int) or (isinstance(spec, str) and spec.lstrip("-").isdigit()):
        index = int(spec)
        match = next((d for d in devices if d.index == index), None)
        if match is None:
            raise RuntimeError(f"No input device with index {index}.")
        return match

    needle = str(spec).lower()
    matches = [d for d in devices if needle in d.name.lower()]
    if not matches:
        raise RuntimeError(f"No input device matching {spec!r}.")
    return matches[0]
