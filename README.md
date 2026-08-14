# buddy_agent

A macOS screen-and-audio copilot. It watches a screen you pick, listens to your computer's audio, and answers questions with an OpenAI model. Everything it hears and sees is kept as context for the next question.

It is built from three pieces, each usable on its own from the CLI:

1. **Share picker** — a Zoom-style "choose what to share" dialog listing every screen and window with a live thumbnail.
2. **Live transcription** — captures computer audio and transcribes it with a local Whisper model. No audio leaves the machine.
3. **Mouse control** — clicks, scrolls and drags on a screen or window.

## Requirements

- macOS 12.3+ (ScreenCaptureKit path; older versions fall back to the legacy CGWindowList APIs)
- Python 3.11+
- Homebrew, for the two native dependencies below
- An OpenAI API key

## Setup

```bash
git clone <repo-url> buddy_agent
cd buddy_agent

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env      # then add your API key
```

Two models are configured separately in `.env`, because the jobs differ:

| Variable | Used for |
| --- | --- |
| `OPENAI_VISION_MODEL` | reading screenshots |
| `OPENAI_TEXT_MODEL` | reasoning over transcripts and screen context |
| `WHISPER_MODEL` | local speech-to-text (`tiny`…`large-v3`) |

### Native dependencies

```bash
brew install portaudio          # required by sounddevice (audio capture)
brew install blackhole-2ch      # required to capture system audio (see below)
```

### macOS permissions

Grant permission to the app that *launches* Python — Terminal, iTerm or Visual Studio Code — not to Python itself.

| Feature | Permission | Where |
| --- | --- | --- |
| Screen capture | Screen Recording | System Settings > Privacy & Security > Screen Recording |
| Transcription | Microphone | System Settings > Privacy & Security > Microphone |
| Mouse control | Accessibility | System Settings > Privacy & Security > Accessibility |

After enabling Screen Recording you must **quit and reopen** the host app for the change to take effect. Running `python main.py` without the permission prints a hint and opens the settings pane for you.

## Running the copilot

```bash
python main.py
```

On first launch it asks for a mode, then opens the thumbnail picker so you can see which screen is which. Both choices are remembered, so later launches go straight to the prompt and restore your previous context.

| Mode | Meaning |
| --- | --- |
| `manual` | you click, scroll and drag yourself |
| `auto` | the tool drives the mouse — **not implemented yet**, behaves like manual |

### Commands

Every command starts with `/` and autocompletes: type `/se` and `lect screen` appears in grey; press **Tab** or **→** to accept it.

| Command | What it does |
| --- | --- |
| `/mode manual` · `/mode auto` | switch mode (remembered) |
| `/select screen` | re-pick the screen from a thumbnail picker (remembered) |
| `/listen` | start transcribing computer audio; plays a sound, logs each line as it is spoken |
| `/stop` | stop transcribing; plays a different sound |
| `/capture` | screenshot the screen and have the vision model describe it |
| `/answer` | screenshot the screen, read the question on it, and answer using stored context |
| `/summarize` | key takeaways, questions and answers so far (does not change stored context) |
| `/compact` | replace stored context with a short summary |
| `/empty` | delete all stored context |
| `/status` | show mode, screen, listening state and context size |
| `/help` · `/exit` | list commands · quit |

### Context

Everything heard (`/listen`) and seen (`/capture`, `/answer`) is appended to a context store and fed into the next `/answer`. It survives restarts.

State lives in `~/.buddy_agent/` (override with `BUDDY_AGENT_HOME`):

- `settings.json` — chosen mode and screen
- `context.json` — transcripts, screen descriptions and answers

`/summarize` reads the store and prints key takeaways, questions with their answers, and open items; it leaves the store untouched. `/compact` summarises the store *and replaces it*, for when it grows large; `/empty` wipes it. None of them touch your mode or screen choice.

Screenshots are compressed to stay under 1 MB before being sent: quality is stepped down first, then dimensions.

## POC 1 — Share picker

```bash
python main.py --pick           # open the picker window
python main.py --list           # print screens and windows, then exit
python main.py --dump ./out     # write a thumbnail PNG per source, then exit
```

In the window: click a card to select, double-click or press **Share** to confirm, **Refresh** to re-enumerate. The chosen source is printed on exit; exit code is `0` on selection, `1` on cancel, `2` if Screen Recording is denied.

## POC 2 — Live transcription

### Routing system audio

macOS has no API that hands speaker output to a recording process, so a virtual loopback device is required. With `blackhole-2ch` installed:

1. Open **Audio MIDI Setup**.
2. Click **+** > **Create Multi-Output Device**.
3. Tick both your real speakers and **BlackHole 2ch**.
4. Set that Multi-Output Device as the system output (System Settings > Sound > Output).

You now hear audio normally *and* BlackHole receives a copy. Confirm the app sees it:

```bash
python main.py --list-audio-devices
```

```
Input devices (9):
  [6] BlackHole 2ch (loopback)  2ch @ 48000 Hz
  [7] MacBook Air Microphone  1ch @ 48000 Hz
  ...

System audio source: BlackHole 2ch
```

### Running

```bash
python main.py --listen                                   # auto-picks the loopback device
python main.py --listen --audio-device default            # transcribe the microphone instead
python main.py --listen --audio-device 6                  # pick by index or name substring
python main.py --listen --model base --language en        # faster, English-only
python main.py --listen --transcript session.txt          # also append timestamped lines to a file
```

Output is logged live, one line per utterance:

```
13:43:42  listening on 'BlackHole 2ch (loopback)' — press Ctrl+C to stop
13:43:57  Hello there, this is a test of the live transcription pipeline.
```

Press **Ctrl+C** to stop; the in-progress utterance is flushed before exit.

### Options

| Flag | Default | Notes |
| --- | --- | --- |
| `--audio-device` | auto-detect loopback | Index, name substring, or `default` for the system input |
| `--model` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3`. Smaller is faster and less accurate |
| `--compute-type` | `int8` | CTranslate2 precision: `int8`, `int8_float32`, `float32` |
| `--language` | auto-detect | Pin with e.g. `en` to skip detection and improve accuracy |
| `--transcript` | — | Append `[HH:MM:SS] text` lines to a file |

The model is downloaded from Hugging Face on first use and cached in `~/.cache/huggingface`; subsequent runs are fully offline.

## POC 3 — Mouse control

Posts synthetic mouse events through CGEvent, so any app reacts as if a real mouse did it.

### Coordinate spaces

All coordinates end up as **global display points with a top-left origin**. On a multi-monitor setup a display above or left of the main one has negative coordinates — that is normal. Pick how you want to express the point with `--space`:

| `--space` | Meaning | Example |
| --- | --- | --- |
| `screen` (default) | Global points | `--click 860 -525` |
| `window` | Points relative to the target's top-left | `--target 2657 --space window --click 100 50` |
| `fraction` | 0..1 fractions of the target's size | `--target 2657 --space fraction --click 0.5 0.5` |

`window` and `fraction` require `--target`, given as a window/screen id (from `--list`) or a name substring. The target's frame is re-read at action time, so a window that has moved since enumeration is still hit correctly.

> Points are not pixels. On a Retina display one point is two pixels, so halve coordinates taken from a captured thumbnail before passing them in.

### Running

Start with `--dry-run`, which resolves and prints the coordinates without posting anything:

```bash
python main.py --cursor                                              # print cursor position
python main.py --dry-run --target 2657 --space fraction --click 0.5 0.5
```

```
target: Code — README.md — buddy_agent at (-100, -1050) 1920x1050
[dry-run] left click x1 at (860, -525)
```

Then drop `--dry-run` to act:

```bash
python main.py --click 860 -525                                      # click at a screen point
python main.py --click 0.5 0.5 --target Safari --space fraction      # click the centre of a window
python main.py --click 200 300 --button right                        # right click
python main.py --click 200 300 --clicks 2                            # double click
python main.py --scroll -600 --target Safari --space fraction        # scroll down inside a window
python main.py --scroll 300                                          # scroll up at the cursor
python main.py --drag 100 100 400 400 --target Finder --space window # drag within a window
```

The target app is focused first; pass `--no-activate` to skip that.

### Options

| Flag | Default | Notes |
| --- | --- | --- |
| `--target` | — | Window/screen id or name substring; required by `window` and `fraction` spaces |
| `--space` | `screen` | `screen`, `window` or `fraction` |
| `--button` | `left` | `left`, `right` or `middle` |
| `--clicks` | `1` | `2` for a double click |
| `--at` | cursor, or target centre | Where `--scroll` happens |
| `--scroll-x` | `0` | Horizontal scroll amount |
| `--duration` | `0.6` | Drag duration in seconds |
| `--dry-run` | off | Resolve and print without posting events |
| `--no-activate` | off | Do not focus the target app first |

Scroll sign follows the content: positive `--scroll` moves up, negative moves down.

## Troubleshooting

**`OPENAI_API_KEY is not set`** — run `cp .env.example .env` and add your key.

**`No screen selected`** — run `/select screen`.

**`No system-audio loopback device found`** — BlackHole is not installed or the Multi-Output Device is not selected as system output. Verify with `--list-audio-devices`.

**`PortAudio is not installed`** — run `brew install portaudio` and reinstall `sounddevice`.

**Nothing is transcribed** — check that audio is actually playing through the Multi-Output Device, and that the source is speech. Silence and music are dropped by the voice-activity filter.

**`dropped N audio blocks`** on exit — transcription fell behind realtime. Use a smaller `--model`.

**Thumbnails are blank or the picker is empty** — Screen Recording permission is missing or was granted after the host app started. Re-grant, then quit and reopen Terminal/VS Code.

**Clicks land in the wrong place** — you are probably passing pixels where points are expected on a Retina display; halve them. Confirm the resolved point with `--dry-run` first.

**Clicks do nothing** — Accessibility permission is missing, or the target window was not focused. Check with `--cursor`, and avoid `--no-activate`.

**A drag does not register** — some apps need a slower gesture before they accept a drop. Raise `--duration`.

## Layout

```
main.py             CLI entry point; no flags starts the copilot
copilot/
  config.py         .env settings, including the two model names
  store.py          persisted mode, screen choice and context
  vision.py         screen capture compressed under 1 MB
  brain.py          OpenAI calls: vision describes, text model reasons
  session.py        actions behind listen/capture/answer/compact
  commands.py       slash command list and dispatch
  repl.py           prompt loop with inline autocomplete
sharepicker/
  sources.py        enumerate screens and windows (ScreenCaptureKit, Quartz fallback)
  capture.py        thumbnail capture and permission handling
  ui.py             Tkinter picker window
transcriber/
  devices.py        audio input discovery and loopback detection
  capture.py        PortAudio stream, resampling, speech segmentation
  engine.py         local faster-whisper model wrapper
  live.py           capture thread + decode worker, live logging
controller/
  permissions.py    Accessibility permission handling
  mouse.py          CGEvent click, scroll and drag
  targets.py        live window geometry, focus, coordinate spaces
```

## Status

Early stage, not production code.

Copilot:

- `auto` mode is accepted and remembered but does nothing yet; commands behave as in manual mode.
- Context is trimmed by character count, not tokens, so a very long session should be `/compact`ed.

Transcription:

- Verified against clean speech; overlapping speakers, music and noisy rooms will need threshold tuning in `SegmenterConfig`.
- Utterances are cut at 10 seconds, so a long uninterrupted monologue is split mid-sentence.
- Segmentation is energy-based, so it depends on audible pauses between utterances.

Mouse control:

- Click, scroll and drag were each verified against a live test window; keyboard input is not implemented.
- Coordinates are geometric only. There is no notion of *what* is under the point, so a moved or resized UI silently mis-clicks. Targeting elements by role or label would need the Accessibility (AXUIElement) API.
- Event pacing (`MouseConfig`) is tuned for typical apps; some will need slower settings.
