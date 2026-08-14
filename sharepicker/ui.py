"""Tkinter picker UI that mimics the Zoom / Google Meet "choose what to share" dialog."""

from __future__ import annotations

import os
import queue
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import ttk
from typing import Callable

from PIL import Image, ImageTk

from .capture import capture_thumbnail, ensure_screen_recording_permission, open_screen_recording_settings
from .sources import SCREEN_RECORDING_HINT, CaptureSource, list_sources

THUMB_W, THUMB_H = 240, 150
COLUMNS = 3

BG = "#1c1c1e"
CARD_BG = "#2c2c2e"
CARD_SELECTED = "#0a84ff"
TEXT = "#f2f2f7"
MUTED = "#98989f"


class ScrollableGrid(ttk.Frame):
    """A vertically scrollable container holding a grid of cards."""

    def __init__(self, master: tk.Misc):
        super().__init__(master)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=BG)

        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _on_wheel(self, event: tk.Event) -> None:
        if self.winfo_ismapped():
            self.canvas.yview_scroll(-1 * int(event.delta), "units")

    def clear(self) -> None:
        for child in self.inner.winfo_children():
            child.destroy()


class SourceCard(tk.Frame):
    """One thumbnail tile: preview image plus a caption."""

    def __init__(self, master: tk.Misc, source: CaptureSource, on_select: Callable[[CaptureSource], None],
                 on_confirm: Callable[[CaptureSource], None]):
        super().__init__(master, bg=CARD_BG, highlightthickness=3, highlightbackground=CARD_BG, bd=0)
        self.source = source

        # A blank image keeps the label sized in pixels rather than text cells.
        self._photo = ImageTk.PhotoImage(Image.new("RGB", (THUMB_W, THUMB_H), "#111113"))
        self.preview = tk.Label(self, image=self._photo, text="Loading…", compound="center",
                                bg="#111113", fg=MUTED, bd=0)
        self.preview.pack(padx=6, pady=(6, 4))

        caption = source.display_name
        if len(caption) > 42:
            caption = caption[:39] + "…"
        self.caption = tk.Label(self, text=caption, bg=CARD_BG, fg=TEXT, font=("SF Pro Text", 11),
                                wraplength=THUMB_W, justify="center")
        self.caption.pack(padx=6, pady=(0, 8))

        for widget in (self, self.preview, self.caption):
            widget.bind("<Button-1>", lambda _e: on_select(source))
            widget.bind("<Double-Button-1>", lambda _e: on_confirm(source))

    def set_image(self, image: Image.Image) -> None:
        canvas = Image.new("RGB", (THUMB_W, THUMB_H), "#111113")
        canvas.paste(image, ((THUMB_W - image.width) // 2, (THUMB_H - image.height) // 2))
        self._photo = ImageTk.PhotoImage(canvas)
        self.preview.configure(image=self._photo, text="")

    def set_error(self, message: str) -> None:
        self.preview.configure(text=message, fg="#ff453a")

    def set_selected(self, selected: bool) -> None:
        color = CARD_SELECTED if selected else CARD_BG
        self.configure(highlightbackground=color, highlightcolor=color)


class SharePicker:
    def __init__(self, on_choose: Callable[[CaptureSource], None] | None = None, screens_only: bool = False):
        self.on_choose = on_choose
        self.screens_only = screens_only
        self.selection: CaptureSource | None = None
        self.result: CaptureSource | None = None
        self._cards: dict[str, SourceCard] = {}
        self._results: queue.Queue[tuple[str, Image.Image | None, str]] = queue.Queue()
        self._pool = ThreadPoolExecutor(max_workers=3)
        self._drain_job: str | None = None

        self.root = tk.Tk()
        self.root.title("Choose a screen" if screens_only else "Choose what to share")
        self.root.geometry("860x620")
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self._cancel)

        self._build_layout()
        self.root.after(50, self._bootstrap)
        self.root.after(60, self._drain_results)

    # ---------------------------------------------------------------- layout

    def _build_layout(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=CARD_BG, foreground=TEXT, padding=(18, 8), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", CARD_SELECTED)], foreground=[("selected", "#ffffff")])
        style.configure("TFrame", background=BG)

        header = tk.Label(self.root, text="Select a screen" if self.screens_only else "Select a window or screen to share",
                          bg=BG, fg=TEXT, font=("SF Pro Display", 16, "bold"))
        header.pack(anchor="w", padx=20, pady=(18, 10))

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=16)

        self.screens_grid = ScrollableGrid(self.notebook)
        self.notebook.add(self.screens_grid, text="Screens")
        self.windows_grid: ScrollableGrid | None = None
        if not self.screens_only:
            self.windows_grid = ScrollableGrid(self.notebook)
            self.notebook.add(self.windows_grid, text="Windows")

        footer = tk.Frame(self.root, bg=BG)
        footer.pack(fill="x", padx=20, pady=14)

        self.status = tk.Label(footer, text="", bg=BG, fg=MUTED, font=("SF Pro Text", 11))
        self.status.pack(side="left")

        self.share_button = tk.Button(footer, text="Use screen" if self.screens_only else "Share",
                                      command=self._confirm, state="disabled",
                                      highlightbackground=BG, default="active")
        self.share_button.pack(side="right", padx=(8, 0))
        tk.Button(footer, text="Cancel", command=self._cancel, highlightbackground=BG).pack(side="right")
        tk.Button(footer, text="Refresh", command=self.refresh, highlightbackground=BG).pack(side="right", padx=(0, 8))
        self.settings_button = tk.Button(footer, text="Open System Settings",
                                         command=open_screen_recording_settings, highlightbackground=BG)

    def _show_permission_error(self, message: str) -> None:
        self.status.configure(text=message, fg="#ff453a", wraplength=520, justify="left")
        self.settings_button.pack(side="right", padx=(0, 8))

    # ------------------------------------------------------------- lifecycle

    def _bootstrap(self) -> None:
        if not ensure_screen_recording_permission():
            self._show_permission_error(SCREEN_RECORDING_HINT)
            return
        self.refresh()

    def refresh(self) -> None:
        self.selection = None
        self.share_button.configure(state="disabled")
        self._cards.clear()
        self.screens_grid.clear()
        if self.windows_grid is not None:
            self.windows_grid.clear()
        self.status.configure(text="Looking for shareable content…", fg=MUTED)

        try:
            screens, windows = list_sources(exclude_pids={os.getpid()})
        except PermissionError as exc:
            self._show_permission_error(str(exc))
            return
        except Exception as exc:  # noqa: BLE001 - surfaced to the user in the footer
            self.status.configure(text=f"Could not list sources: {exc}", fg="#ff453a")
            return

        self.settings_button.pack_forget()
        self._populate(self.screens_grid, screens)
        if self.windows_grid is not None:
            self._populate(self.windows_grid, windows)
            self.status.configure(text=f"{len(screens)} screen(s), {len(windows)} window(s)", fg=MUTED)
        else:
            self.status.configure(text=f"{len(screens)} screen(s)", fg=MUTED)

    def _populate(self, grid: ScrollableGrid, sources: list[CaptureSource]) -> None:
        for column in range(COLUMNS):
            grid.inner.grid_columnconfigure(column, weight=1)

        for index, source in enumerate(sources):
            card = SourceCard(grid.inner, source, self._select, self._confirm_with)
            card.grid(row=index // COLUMNS, column=index % COLUMNS, padx=10, pady=10, sticky="nsew")
            self._cards[source.key] = card
            self._pool.submit(self._capture, source)

    def _capture(self, source: CaptureSource) -> None:
        try:
            image = capture_thumbnail(source, THUMB_W, THUMB_H)
            self._results.put((source.key, image, ""))
        except Exception as exc:  # noqa: BLE001 - reported inside the card
            self._results.put((source.key, None, str(exc)))

    def _drain_results(self) -> None:
        while True:
            try:
                key, image, error = self._results.get_nowait()
            except queue.Empty:
                break
            card = self._cards.get(key)
            if card is None or not card.winfo_exists():
                continue
            if image is not None:
                card.set_image(image)
            else:
                card.set_error(f"Preview unavailable\n{error}")
        self._drain_job = self.root.after(60, self._drain_results)

    # -------------------------------------------------------------- actions

    def _select(self, source: CaptureSource) -> None:
        for key, card in self._cards.items():
            card.set_selected(key == source.key)
        self.selection = source
        self.share_button.configure(state="normal")
        self.status.configure(text=f"Selected: {source.display_name}", fg=TEXT)

    def _confirm_with(self, source: CaptureSource) -> None:
        self._select(source)
        self._confirm()

    def _confirm(self) -> None:
        if self.selection is None:
            return
        self.result = self.selection
        if self.on_choose:
            self.on_choose(self.result)
        self._close()

    def _cancel(self) -> None:
        self.result = None
        self._close()

    def _close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
        if self._drain_job is not None:
            self.root.after_cancel(self._drain_job)
            self._drain_job = None
        self.root.quit()

    def _teardown(self) -> None:
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        # macOS drops the window only as the event loop drains after destroy, and
        # the passes must be spaced in real time or the window stays on screen.
        for _ in range(10):
            try:
                self.root.update()
            except tk.TclError:
                break
            time.sleep(0.05)

    def run(self) -> CaptureSource | None:
        try:
            self.root.mainloop()
        finally:
            self._teardown()
        return self.result


def run_picker(
    on_choose: Callable[[CaptureSource], None] | None = None,
    screens_only: bool = False,
) -> CaptureSource | None:
    """Show the picker and return the chosen source, or None if cancelled."""
    return SharePicker(on_choose, screens_only).run()
