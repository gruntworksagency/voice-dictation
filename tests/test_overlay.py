from types import SimpleNamespace

from voicedictation.overlay import (
    HEIGHT,
    HISTORY_LIMIT,
    HISTORY_PREVIEW_CHARS,
    WIDTH,
    Overlay,
)


class FakeWindow:
    def __init__(self, x=100, y=200):
        self.x = x
        self.y = y
        self.geometries = []
        self.withdrawn = False

    def winfo_x(self):
        return self.x

    def winfo_y(self):
        return self.y

    def geometry(self, value):
        self.geometries.append(value)
        coordinates = value.removeprefix(f"{WIDTH}x{HEIGHT}")
        split = max(coordinates.rfind("+"), coordinates.rfind("-", 1))
        self.x = int(coordinates[:split])
        self.y = int(coordinates[split:])

    def withdraw(self):
        self.withdrawn = True

    def deiconify(self):
        self.withdrawn = False


def make_overlay(on_move=None):
    overlay = Overlay.__new__(Overlay)
    overlay.window = FakeWindow()
    overlay._on_move = on_move
    overlay._drag_origin = None
    overlay._drag_window_origin = None
    overlay._height = HEIGHT
    overlay._history = []
    overlay._history_open = False
    overlay._minimized = False
    overlay._settings = SimpleNamespace(overlay_enabled=True)
    return overlay


def test_drag_moves_from_the_original_window_position():
    overlay = make_overlay()
    overlay._begin_drag(SimpleNamespace(x_root=300, y_root=400))
    overlay._drag(SimpleNamespace(x_root=325, y_root=365))

    assert overlay.window.geometries == [f"{WIDTH}x{HEIGHT}+125+165"]


def test_drag_position_is_saved_once_on_release():
    saved = []
    overlay = make_overlay(lambda x, y: saved.append((x, y)))
    overlay._begin_drag(SimpleNamespace(x_root=300, y_root=400))
    overlay._drag(SimpleNamespace(x_root=325, y_root=365))
    assert saved == []

    overlay._end_drag(SimpleNamespace())
    assert saved == [(125, 165)]
    assert overlay._drag_origin is None


def test_geometry_supports_monitors_left_of_the_primary_display():
    assert Overlay._geometry(-300, 40) == f"{WIDTH}x{HEIGHT}-300+40"


def test_history_is_limited_to_five_newest_full_transcripts():
    overlay = make_overlay()
    for index in range(HISTORY_LIMIT + 2):
        overlay.add_transcript(f"full transcript {index}")

    assert overlay._history == [
        f"full transcript {index}"
        for index in range(HISTORY_LIMIT + 1, 1, -1)
    ]


def test_history_preview_is_one_line_and_truncated():
    preview = Overlay._preview("first line\nsecond line " + "x" * 100)
    assert "\n" not in preview
    assert len(preview) == HISTORY_PREVIEW_CHARS
    assert preview.endswith("…")


def test_history_click_copies_the_complete_not_previewed_text():
    copied = []
    overlay = make_overlay()
    overlay._on_copy_history = copied.append
    overlay._detail = ""
    overlay.refresh = lambda: None
    full = "line one\nline two " + "x" * 100

    assert overlay._copy_history(full) == "break"
    assert copied == [full]


def test_minimize_stays_hidden_until_explicitly_restored():
    overlay = make_overlay()

    assert overlay._minimize() == "break"
    assert overlay.window.withdrawn is True
    assert overlay._minimized is True

    overlay.show()
    assert overlay.window.withdrawn is True

    overlay.restore()
    assert overlay.window.withdrawn is False
    assert overlay._minimized is False
