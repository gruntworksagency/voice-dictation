"""Slice 3: the compact movable overlay.

NOT executed on Windows during development (TASK-315). All display decisions come
from ``presentation.build_overlay``, which is tested; this file only draws them.

The overlay is deliberately small, borderless, always-on-top, and draggable.
On Windows it does not activate when clicked, so moving it during recording does
not make focus verification reject the eventual transcript.
"""

from __future__ import annotations

import logging
import time
import tkinter as tk

from .presentation import build_overlay
from .session import SessionState

log = logging.getLogger(__name__)

WIDTH = 286
HEIGHT = 108
HISTORY_LIMIT = 5
HISTORY_PREVIEW_CHARS = 34
BORDER_WIDTH = 2
BORDER_COLOR = "#34393d"
CORNER_RADIUS = 3
WINDOW_OPACITY = 0.95
CHASSIS = "#181b1e"
CHASSIS_RAISED = "#22262a"
LCD_BEZEL = "#07090a"
LCD_BACKGROUND = "#0b1111"
LCD_FOREGROUND = "#b8d5cc"
LCD_DIM = "#52635f"
ACTIVE_RED = "#ff4b45"
#: How long a terminal state stays on screen before the overlay hides itself.
LINGER_SECONDS = 2.0


class Overlay:
    def __init__(
        self, root: tk.Misc, settings, *, on_move=None, on_copy_history=None
    ) -> None:
        self._settings = settings
        self._on_move = on_move
        self._on_copy_history = on_copy_history
        self._state = SessionState.IDLE
        self._started_at: float | None = None
        self._level = 0.0
        self._detail = ""
        self._drag_origin: tuple[int, int] | None = None
        self._drag_window_origin: tuple[int, int] | None = None
        self._history: list[str] = []
        self._history_open = False
        self._opens_upward = False
        self._minimized = False
        self._height = HEIGHT

        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)  # no title bar
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", WINDOW_OPACITY)
        self.window.withdraw()

        self.frame = tk.Frame(
            self.window,
            padx=8,
            pady=6,
            borderwidth=0,
            highlightthickness=BORDER_WIDTH,
            highlightbackground=BORDER_COLOR,
            highlightcolor=BORDER_COLOR,
        )
        self.frame.pack(fill="both", expand=True)

        self.header = tk.Frame(self.frame, height=20, background=CHASSIS)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)

        self.brand_label = tk.Label(
            self.header,
            text="●  VOICE DICTATION",
            font=("Segoe UI", 7, "bold"),
            anchor="w",
            foreground="#8d9499",
            background=CHASSIS,
        )
        self.brand_label.pack(side="left", fill="both", expand=True)

        self.history_button = tk.Label(
            self.header,
            text="▼",
            font=("Segoe UI Symbol", 8),
            width=3,
            anchor="center",
            cursor="hand2",
            foreground="#8d9499",
            background=CHASSIS,
        )
        self.history_button.pack(side="right", fill="y", padx=(4, 0))
        self.history_button.bind("<Button-1>", self._toggle_history)

        self.minimize_button = tk.Label(
            self.header,
            text="−",
            font=("Segoe UI Symbol", 12, "bold"),
            width=3,
            anchor="center",
            cursor="hand2",
            foreground="#8d9499",
            background=CHASSIS,
        )
        self.minimize_button.pack(side="right", fill="y")
        self.minimize_button.bind("<Button-1>", self._minimize)

        self.body = tk.Frame(self.frame, background=CHASSIS)
        self.body.pack(fill="both", expand=True, pady=(2, 0))

        self.lcd_bezel = tk.Frame(
            self.body,
            background=LCD_BEZEL,
            padx=3,
            pady=3,
            highlightthickness=1,
            highlightbackground="#353b3d",
        )
        self.lcd_bezel.pack(side="left", fill="both", expand=True, padx=(0, 8))

        self.lcd = tk.Frame(self.lcd_bezel, background=LCD_BACKGROUND, padx=7, pady=4)
        self.lcd.pack(fill="both", expand=True)

        self.label = tk.Label(
            self.lcd,
            font=("Consolas", 11, "bold"),
            anchor="w",
            foreground=LCD_FOREGROUND,
            background=LCD_BACKGROUND,
        )
        self.label.pack(fill="x")

        self.meter = tk.Label(
            self.lcd,
            font=("Consolas", 9),
            anchor="w",
            foreground=LCD_DIM,
            background=LCD_BACKGROUND,
        )
        self.meter.pack(fill="x")

        self.detail_label = tk.Label(
            self.lcd,
            font=("Consolas", 7),
            anchor="w",
            foreground=LCD_DIM,
            background=LCD_BACKGROUND,
        )
        self.detail_label.pack(fill="x")

        self.mic_canvas = tk.Canvas(
            self.body,
            width=62,
            height=62,
            background=CHASSIS_RAISED,
            highlightthickness=1,
            highlightbackground="#30353a",
            borderwidth=0,
        )
        self.mic_canvas.pack(side="right", fill="y")
        self._mic_images = self._build_mic_images()

        self.history_panel = tk.Frame(self.frame)

        for widget in (
            self.window,
            self.frame,
            self.header,
            self.brand_label,
            self.body,
            self.lcd_bezel,
            self.lcd,
            self.label,
            self.meter,
            self.detail_label,
            self.mic_canvas,
        ):
            widget.configure(cursor="fleur")
            widget.bind("<Button-1>", self._begin_drag)
            widget.bind("<B1-Motion>", self._drag)
            widget.bind("<ButtonRelease-1>", self._end_drag)

        self._place()
        self._prevent_activation()
        self._round_corners()

    # -- geometry --------------------------------------------------------------

    def _place(self) -> None:
        x = self._settings.overlay_x
        y = self._settings.overlay_y
        if x is None or y is None:
            screen_w = self.window.winfo_screenwidth()
            screen_h = self.window.winfo_screenheight()
            x = screen_w - WIDTH - 24
            y = screen_h - HEIGHT - 96  # above the taskbar
        self.window.geometry(self._geometry(int(x), int(y), HEIGHT))

    def _begin_drag(self, event) -> None:
        self._drag_origin = (event.x_root, event.y_root)
        self._drag_window_origin = (self.window.winfo_x(), self.window.winfo_y())

    def _drag(self, event) -> None:
        if self._drag_origin is None or self._drag_window_origin is None:
            return
        dx = event.x_root - self._drag_origin[0]
        dy = event.y_root - self._drag_origin[1]
        x = self._drag_window_origin[0] + dx
        y = self._drag_window_origin[1] + dy
        self.window.geometry(self._geometry(x, y, self._height))

    def _end_drag(self, _event) -> None:
        if self._drag_origin is None:
            return
        x, y = self.window.winfo_x(), self.window.winfo_y()
        if self._history_open and self._opens_upward:
            y += self._height - HEIGHT
        self._drag_origin = None
        self._drag_window_origin = None
        if self._on_move is not None:
            self._on_move(x, y)

    @staticmethod
    def _geometry(x: int, y: int, height: int = HEIGHT) -> str:
        """Tk geometry with valid signs, including monitors left of x=0."""
        return f"{WIDTH}x{height}{x:+d}{y:+d}"

    def _prevent_activation(self) -> None:
        """Let Windows receive drag events without stealing foreground focus."""
        try:
            import ctypes

            self.window.update_idletasks()
            user32 = ctypes.windll.user32
            hwnd = int(self.window.winfo_id())
            parent = int(user32.GetParent(hwnd))
            if parent:
                hwnd = parent
            gwl_exstyle = -20
            ws_ex_noactivate = 0x08000000
            style = user32.GetWindowLongW(hwnd, gwl_exstyle)
            user32.SetWindowLongW(hwnd, gwl_exstyle, style | ws_ex_noactivate)
        except Exception as exc:
            # Other platforms and older Tk builds still retain normal dragging.
            log.debug("could not make overlay non-activating: %s", exc)

    def _round_corners(self) -> None:
        """Apply a nearly-square region with a subtle clipped outline."""
        try:
            import ctypes

            self.window.update_idletasks()
            user32 = ctypes.windll.user32
            hwnd = int(self.window.winfo_id())
            parent = int(user32.GetParent(hwnd))
            if parent:
                hwnd = parent
            self.frame.configure(
                highlightthickness=1,
                highlightbackground=BORDER_COLOR,
                highlightcolor=BORDER_COLOR,
            )
            gdi32 = ctypes.windll.gdi32
            diameter = CORNER_RADIUS * 2
            region = gdi32.CreateRoundRectRgn(
                0, 0, WIDTH + 1, self._height + 1, diameter, diameter
            )
            if not region:
                raise OSError("CreateRoundRectRgn failed")
            # On success Windows owns the region handle; it must not be deleted.
            if not user32.SetWindowRgn(hwnd, region, True):
                gdi32.DeleteObject(region)
                raise OSError("SetWindowRgn failed")
        except Exception as exc:
            # Rounded regions are cosmetic; retain the bordered rectangle if
            # the native API or window manager does not support them.
            log.debug("could not round overlay corners: %s", exc)

    def _minimize(self, _event=None) -> str:
        if self._history_open:
            self._close_history()
        self._minimized = True
        self.window.withdraw()
        return "break"

    # -- recent history -------------------------------------------------------

    @staticmethod
    def _preview(text: str) -> str:
        one_line = " ".join(text.split())
        if len(one_line) <= HISTORY_PREVIEW_CHARS:
            return one_line
        return one_line[: HISTORY_PREVIEW_CHARS - 1].rstrip() + "…"

    def add_transcript(self, text: str) -> None:
        """Retain a small, process-local history; never persisted to disk."""
        self._history.insert(0, text)
        del self._history[HISTORY_LIMIT:]
        if self._history_open:
            self._render_history()

    def _toggle_history(self, _event=None) -> str:
        if self._history_open:
            self._close_history()
        else:
            self._open_history()
        return "break"

    def _open_history(self) -> None:
        if self._history_open:
            return
        self._history_open = True
        self.history_button.configure(text="▲")
        self._render_history()
        self.history_panel.pack(fill="both", expand=True, padx=2, pady=(8, 2))
        self.window.update_idletasks()

        old_y = self.window.winfo_y()
        old_bottom = old_y + HEIGHT
        # Ask Tk how tall the rendered rows actually are. Font metrics differ
        # across Windows scaling settings, so fixed row arithmetic clips the
        # footer at 125%/150% display scale.
        self._height = HEIGHT + self.history_panel.winfo_reqheight() + 12
        screen_bottom = self.window.winfo_screenheight()
        self._opens_upward = old_y + self._height > screen_bottom
        new_y = old_bottom - self._height if self._opens_upward else old_y
        self.window.geometry(self._geometry(self.window.winfo_x(), new_y, self._height))
        self._round_corners()

    def _close_history(self) -> None:
        if not self._history_open:
            return
        x, y = self.window.winfo_x(), self.window.winfo_y()
        if self._opens_upward:
            y += self._height - HEIGHT
        self.history_panel.pack_forget()
        self.history_button.configure(text="▼")
        self._history_open = False
        self._opens_upward = False
        self._height = HEIGHT
        self.window.geometry(self._geometry(x, y, HEIGHT))
        self._round_corners()

    def _render_history(self) -> None:
        for child in self.history_panel.winfo_children():
            child.destroy()

        background = CHASSIS
        foreground = "#c2c7ca"
        if not self._history:
            empty = tk.Label(
                self.history_panel,
                text="No recent transcripts",
                anchor="w",
                padx=4,
                pady=3,
                background=background,
                foreground=foreground,
            )
            empty.pack(fill="x")
        else:
            for text in self._history:
                row = tk.Label(
                    self.history_panel,
                    text=self._preview(text),
                    anchor="w",
                    padx=4,
                    pady=3,
                    cursor="hand2",
                    background=background,
                    foreground=foreground,
                )
                row.pack(fill="x")
                row.bind("<Button-1>", lambda _event, value=text: self._copy_history(value))

        clear = tk.Label(
            self.history_panel,
            text="Clear history",
            anchor="center",
            padx=4,
            pady=6,
            cursor="hand2",
            background=background,
            foreground=foreground,
            font=("Segoe UI", 9, "bold"),
        )
        clear.pack(fill="x")
        clear.bind("<Button-1>", self._clear_history)

    def _copy_history(self, text: str) -> str:
        if self._on_copy_history is not None:
            self._on_copy_history(text)
        self._detail = "Copied to clipboard"
        self.refresh()
        return "break"

    def _clear_history(self, _event=None) -> str:
        self._history.clear()
        self._close_history()
        return "break"

    # -- state -----------------------------------------------------------------

    def set_state(self, state: SessionState, detail: str = "") -> None:
        self._state = state
        self._detail = detail
        if state is SessionState.RECORDING:
            self._started_at = time.monotonic()
            self._level = 0.0
        self.show()
        self.refresh()

    def set_level(self, level: float) -> None:
        self._level = level

    def refresh(self) -> None:
        """Redraw. Called on the UI tick so the timer and meter stay live."""
        elapsed = (
            time.monotonic() - self._started_at
            if self._started_at is not None and self._state is SessionState.RECORDING
            else None
        )
        model = build_overlay(
            self._state,
            elapsed=elapsed,
            level=self._level,
            microphone=self._settings.microphone_name or "Default microphone",
            mode="Toggle",
            detail=self._detail,
            theme=self._resolved_theme(),
        )
        self.frame.configure(background=CHASSIS)
        self.label.configure(
            text=model.label.upper()
            + (f"  {model.elapsed}" if model.elapsed else ""),
            fg=ACTIVE_RED if self._state is SessionState.RECORDING else LCD_FOREGROUND,
            background=LCD_BACKGROUND,
        )
        self.meter.configure(
            text=("█" * model.bars).ljust(12, "·")
            if self._state is SessionState.RECORDING
            else "············",
            fg=ACTIVE_RED if self._state is SessionState.RECORDING else LCD_DIM,
            background=LCD_BACKGROUND,
        )
        detail = model.detail or model.microphone
        self.detail_label.configure(
            text=detail.upper()[:25], fg=LCD_DIM, background=LCD_BACKGROUND
        )
        self._draw_microphone(self._state is SessionState.RECORDING)
        # Screen readers announce this rather than inferring meaning from colour.
        try:
            self.window.title(model.accessible_text)
        except Exception:
            pass

    def _draw_microphone(self, active: bool) -> None:
        """Render the supersampled indicator without external image assets."""
        canvas = self.mic_canvas
        canvas.delete("all")
        image = self._mic_images.get(active)
        if image is not None:
            canvas.create_image(31, 31, image=image)
        else:
            canvas.create_text(
                31,
                31,
                text="MIC",
                fill=ACTIVE_RED if active else "#858d92",
                font=("Segoe UI", 8, "bold"),
            )

    def _build_mic_images(self) -> dict[bool, object]:
        """Draw at 6x and downsample so small curves remain anti-aliased."""
        try:
            from PIL import Image, ImageDraw, ImageFilter, ImageTk

            scale = 6
            size = 62
            large = size * scale

            def box(values):
                return tuple(int(value * scale) for value in values)

            def render(active: bool):
                image = Image.new("RGBA", (large, large), CHASSIS_RAISED)

                if active:
                    glow = Image.new("RGBA", image.size, (0, 0, 0, 0))
                    glow_draw = ImageDraw.Draw(glow)
                    glow_draw.ellipse(box((7, 7, 55, 55)), fill=(255, 48, 42, 175))
                    glow = glow.filter(ImageFilter.GaussianBlur(7 * scale))
                    image = Image.alpha_composite(image, glow)

                draw = ImageDraw.Draw(image)
                if active:
                    draw.ellipse(
                        box((12, 12, 50, 50)),
                        fill=ACTIVE_RED,
                        outline="#ff9793",
                        width=2 * scale,
                    )
                    icon = "#fff8f7"
                else:
                    draw.ellipse(
                        box((12, 12, 50, 50)),
                        fill="#292d30",
                        outline="#4b5257",
                        width=2 * scale,
                    )
                    icon = "#858d92"

                stroke = 2 * scale
                draw.rounded_rectangle(
                    box((27.5, 20, 34.5, 34)),
                    radius=3.5 * scale,
                    outline=icon,
                    width=stroke,
                )
                draw.arc(
                    box((23, 24, 39, 41)),
                    start=0,
                    end=180,
                    fill=icon,
                    width=stroke,
                )
                draw.line(box((31, 40, 31, 45)), fill=icon, width=stroke)
                draw.line(box((27, 45, 35, 45)), fill=icon, width=stroke)

                image = image.resize(
                    (size, size), resample=Image.Resampling.LANCZOS
                )
                return ImageTk.PhotoImage(image)

            return {False: render(False), True: render(True)}
        except Exception as exc:
            log.debug("could not build anti-aliased microphone images: %s", exc)
            return {}

    def _resolved_theme(self) -> str:
        theme = getattr(self._settings, "theme", "system")
        if theme in ("light", "dark"):
            return theme
        return detect_windows_theme()

    def show(self) -> None:
        if self._settings.overlay_enabled and not self._minimized:
            self.window.deiconify()

    def restore(self) -> None:
        self._minimized = False
        self.show()

    def hide(self) -> None:
        self.window.withdraw()

    def maybe_hide(self) -> None:
        """Hide once a terminal state has been visible long enough to read."""
        if self._state in (SessionState.COMPLETE, SessionState.CANCELLED):
            self.hide()


def detect_windows_theme() -> str:
    """Follow the Windows app appearance setting; default to light."""
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if value else "dark"
    except Exception:
        return "light"
