"""Entry point: `python main.py` opens the picker; flags allow headless checks."""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import re
import sys
import time

from sharepicker.capture import (
    capture_thumbnail,
    ensure_screen_recording_permission,
    open_screen_recording_settings,
)
from sharepicker.sources import SCREEN_RECORDING_HINT, list_sources


def _slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", text).strip("_")[:60] or "untitled"


def cmd_list() -> int:
    screens, windows = list_sources(exclude_pids={os.getpid()})
    print(f"Screens ({len(screens)}):")
    for source in screens:
        print(f"  [{source.source_id}] {source.display_name}  {source.width}x{source.height}")
    print(f"\nWindows ({len(windows)}):")
    for source in windows:
        print(f"  [{source.source_id}] {source.display_name}  {source.width}x{source.height}")
    return 0


def cmd_dump(directory: str) -> int:
    os.makedirs(directory, exist_ok=True)
    screens, windows = list_sources(exclude_pids={os.getpid()})
    failures = 0
    for source in screens + windows:
        path = os.path.join(directory, f"{source.kind}_{source.source_id}_{_slug(source.display_name)}.png")
        try:
            capture_thumbnail(source).save(path)
            print(f"saved {path}")
        except Exception as exc:  # noqa: BLE001 - reported per source
            failures += 1
            print(f"FAILED {source.display_name}: {exc}", file=sys.stderr)
    return 1 if failures else 0


def cmd_list_audio_devices() -> int:
    from transcriber import find_loopback_device, list_input_devices

    devices = list_input_devices()
    print(f"Input devices ({len(devices)}):")
    for device in devices:
        print(f"  [{device.index}] {device.display_name}  {device.channels}ch @ {device.default_samplerate:.0f} Hz")
    loopback = find_loopback_device()
    print(f"\nSystem audio source: {loopback.name if loopback else 'none installed'}")
    return 0


def cmd_listen(args: argparse.Namespace) -> int:
    from transcriber import EngineConfig, LiveTranscriber, resolve_device, transcript_writer

    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "urllib3", "huggingface_hub", "filelock", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        device = resolve_device(args.audio_device)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2

    config = EngineConfig(model=args.model, language=args.language, compute_type=args.compute_type)
    with contextlib.ExitStack() as stack:
        on_utterance = None
        if args.transcript:
            stream = stack.enter_context(open(args.transcript, "a", encoding="utf-8"))
            on_utterance = transcript_writer(stream)
        try:
            LiveTranscriber(device, config, on_utterance).run()
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 2
    return 0


def cmd_control(args: argparse.Namespace) -> int:
    from controller import (
        ACCESSIBILITY_HINT,
        Mouse,
        bounds_of,
        cursor_position,
        ensure_accessibility_permission,
        find_source,
        open_accessibility_settings,
        resolve_point,
    )
    from controller.targets import activate

    if args.cursor:
        x, y = cursor_position()
        print(f"cursor at ({x:.0f}, {y:.0f})")
        return 0

    if not args.dry_run and not ensure_accessibility_permission():
        print(ACCESSIBILITY_HINT, file=sys.stderr)
        open_accessibility_settings()
        return 2

    try:
        source = find_source(args.target) if args.target else None
        if source is not None:
            rect = bounds_of(source)
            print(f"target: {source.display_name} at ({rect.x:.0f}, {rect.y:.0f}) {rect.width:.0f}x{rect.height:.0f}")
            if not args.dry_run and args.activate:
                activate(source)
                time.sleep(0.4)

        mouse = Mouse(dry_run=args.dry_run)
        if args.click:
            point = resolve_point(*args.click, space=args.space, source=source)
            mouse.click(*point, button=args.button, clicks=args.clicks)
        elif args.drag:
            start = resolve_point(args.drag[0], args.drag[1], space=args.space, source=source)
            end = resolve_point(args.drag[2], args.drag[3], space=args.space, source=source)
            mouse.drag(start, end, button=args.button, duration_s=args.duration)
        elif args.scroll is not None:
            at = args.at or ((0.5, 0.5) if args.space == "fraction" else None)
            if at is None:
                point = cursor_position()
            else:
                point = resolve_point(*at, space=args.space, source=source)
            mouse.scroll(*point, dy=args.scroll, dx=args.scroll_x)
        for action in mouse.actions:
            print(f"{'[dry-run] ' if args.dry_run else ''}{action}")
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="macOS copilot: screen picker, live transcription, mouse control.")
    parser.add_argument("--pick", action="store_true", help="open the share picker window instead of the copilot")
    parser.add_argument("--list", action="store_true", help="print available sources and exit")
    parser.add_argument("--dump", metavar="DIR", help="write a thumbnail for every source into DIR and exit")
    parser.add_argument("--listen", action="store_true", help="transcribe computer audio live and exit on Ctrl+C")
    parser.add_argument("--list-audio-devices", action="store_true", help="print audio input devices and exit")
    parser.add_argument(
        "--audio-device",
        metavar="NAME|INDEX",
        help="input device to listen on; omit to auto-pick a loopback device, or pass 'default' for the microphone",
    )
    parser.add_argument("--model", default="small", help="local Whisper model size (tiny/base/small/medium/large-v3)")
    parser.add_argument("--compute-type", default="int8", help="CTranslate2 compute type (int8, int8_float32, float32)")
    parser.add_argument("--language", help="force a language code such as en; omit to auto-detect")
    parser.add_argument("--transcript", metavar="FILE", help="append timestamped transcript lines to FILE")

    control = parser.add_argument_group("mouse control")
    control.add_argument("--cursor", action="store_true", help="print the cursor position and exit")
    control.add_argument("--click", nargs=2, type=float, metavar=("X", "Y"), help="click at a point")
    control.add_argument(
        "--drag", nargs=4, type=float, metavar=("X1", "Y1", "X2", "Y2"), help="press at the first point, release at the second"
    )
    control.add_argument("--scroll", type=int, metavar="DY", help="scroll vertically; positive is up, negative is down")
    control.add_argument("--scroll-x", type=int, default=0, metavar="DX", help="horizontal scroll amount")
    control.add_argument("--at", nargs=2, type=float, metavar=("X", "Y"), help="where to scroll; defaults to the cursor or target centre")
    control.add_argument("--target", metavar="ID|NAME", help="window or screen to aim at, by id or name substring")
    control.add_argument(
        "--space", choices=("screen", "window", "fraction"), default="screen",
        help="coordinate space: global points, target-relative points, or 0..1 fractions of the target",
    )
    control.add_argument("--button", choices=("left", "right", "middle"), default="left")
    control.add_argument("--clicks", type=int, default=1, help="1 for single, 2 for double click")
    control.add_argument("--duration", type=float, default=0.6, metavar="SECONDS", help="drag duration")
    control.add_argument("--dry-run", action="store_true", help="resolve coordinates and print actions without posting events")
    control.add_argument("--no-activate", dest="activate", action="store_false", help="do not focus the target app first")

    args = parser.parse_args()

    if args.list_audio_devices:
        return cmd_list_audio_devices()
    if args.listen:
        return cmd_listen(args)
    if args.cursor or args.click or args.drag or args.scroll is not None:
        return cmd_control(args)

    if not (args.pick or args.list or args.dump):
        from copilot import run_copilot

        return run_copilot()

    if not ensure_screen_recording_permission():
        print(SCREEN_RECORDING_HINT, file=sys.stderr)
        open_screen_recording_settings()
        return 2

    if args.list:
        return cmd_list()
    if args.dump:
        return cmd_dump(args.dump)

    from sharepicker.ui import run_picker

    choice = run_picker()
    if choice is None:
        print("Cancelled.")
        return 1
    print(f"Selected {choice.kind}: {choice.display_name} (id={choice.source_id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
