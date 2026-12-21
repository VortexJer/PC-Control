"""Claude's cursor: an orange pointer and a typing bar that show what it is doing, always in plain sight.

It is not the mouse cursor: they are transparent windows that let clicks through and never take focus, so they do not
interfere with your mouse or keyboard. They are created with the "no activate" style and only shown with SW_SHOWNOACTIVATE
(Tk, for example, activates its window on creation and would take your focus away: that is why this is pure Win32).

Three independent layers, so they can be seen at the same time: the POINTER (where I click), the BAR (where I type) and the NOTICE banner.
  * Always visible: after acting they stay at REST, still at their last position (the bar does not blink).
  * They enter and leave with a smooth animation (they fade in; the pointer travels in from one side and fades out).
  * Closing the app they act on makes them disappear. Minimizing it only hides them: when it comes back, they reappear where they were.
  * Isolated to the app: they are windows "owned" by it, so another window on top covers them together with it.
  * The colour adapts to the background (orange with a light edge on a dark background, intense orange with a dark edge on a light background,
    blue if the background is already orange) and is chosen again if the background changes.
  * Size: somewhat larger than the Windows cursor; they scale with the window's DPI (never a fixed size).
Visibility is decided on EVERY frame, not once at the start: PC_CONTROL_CURSOR=always (default: visible while the app
is visible), user (only if the user is in the app: appears when they enter, disappears when they leave), off.
"""
import ctypes, ctypes.wintypes as wt, math, os, queue, threading, time
import numpy as np
from PIL import Image, ImageDraw
from . import envvars, visuals, brand

SIZE, HOT = 176, 88                                   # roomy canvas: fits the pointer and its ring up to ~3x scale
EX = 0x00080000 | 0x00000020 | 0x08000000 | 0x00000080   # LAYERED | TRANSPARENT | NOACTIVATE | TOOLWINDOW (NOT topmost: it follows its window)
SS = 4                                                # supersampling to smooth the edges
ARROW = [(0, 0), (0, 19), (5, 15), (8, 22), (12, 20), (9, 14), (15, 14)]   # classic pointer, in pixels at 96 dpi
ARROW_K = 1.0                                         # somewhat larger than before (0.78); the Windows one is no taller than 22 px
RING_S, FADE_IN, FADE_OUT = 0.45, 0.18, 0.22
REST_ALPHA, REST_AFTER = 0.72, 1.2          # at rest (still, a moment after acting) the pointer is a little transparent


def speed(name="CURSOR_SPEED", default="1.5"):
    """PC_CONTROL_CURSOR_SPEED (the pointer) / PC_CONTROL_CARET_SPEED (the typing bar): how much faster than the base animation
    (1 = base, 2 = twice as fast). Read on every move. Defaults chosen by the user from live demos (2026-11-21): pointer 1.5x,
    typing bar 3x."""
    try:
        return max(0.25, min(8.0, float(envvars.get(name, default) or default)))
    except ValueError:
        return float(default)


def glide(p):
    """Easing of the pointer and the bar, the one of Claude in Chrome (cubic-bezier .22,.8,.25,1): quick off the mark and a long soft landing."""
    p = max(0.0, min(1.0, p)); return 1 - (1 - p) ** 3.4


def caret_speed():
    return speed("CARET_SPEED", "3")
LINGER = 1.6            # an indicator (pointer or bar) is shown for AT LEAST this long before yielding to the other: typing is very fast
# RING_S, FADE_IN, FADE_OUT: duration of the click ring and of the fades (s)
try: _winmm = ctypes.windll.winmm
except Exception: _winmm = None
ORANGE, WHITE, DARK = (255, 122, 26), (255, 255, 255), (24, 24, 28)
TITLES = {"pointer": "pc-control-cursor", "caret": "pc-control-caret", "note": "pc-control-note", "mark": "pc-control-mark"}

_u = ctypes.WinDLL("user32", use_last_error=True)
_u.GetAncestor.argtypes = [wt.HWND, wt.UINT]; _u.GetAncestor.restype = wt.HWND
_u.GetForegroundWindow.restype = wt.HWND
_u.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]; _u.MonitorFromWindow.restype = wt.HANDLE
_u.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.c_void_p]


def mode():
    m = envvars.get("CURSOR", "always").strip().lower()
    return m if m in ("user", "always", "off") else "always"


def should_show(m, is_iconic, is_visible_on_screen, user_is_on_it):
    """Pure rule: the cursor only exists when someone can see it and, in user mode, when the user is on that window."""
    if m == "off" or is_iconic or not is_visible_on_screen:
        return False
    return True if m == "always" else bool(user_is_on_it)


def should_hide(m, owner_alive, owner_iconic, owner_visible, user_is_on_it):
    """Pure rule, checked on every frame: the cursor is isolated to the app it acts on. It hides if that window is
    closed, minimized or hidden and, in user mode, while the user is not on it. It is a condition of the moment, not
    a decision taken at the start: when it holds again, the cursor is drawn again."""
    if m == "off" or not owner_alive or owner_iconic or not owner_visible:
        return True
    return m == "user" and not user_is_on_it


def user_is_on(owner):
    """True if the foreground window is (or belongs to) that app. Queried on every frame. (The tests replace it
    to simulate the user entering and leaving without having to activate any window.)"""
    try:
        fg = _u.GetForegroundWindow()
        return bool(fg) and _u.GetAncestor(fg, 2) == owner
    except Exception:
        return False


def _pointer_base():
    """The user's Windows pointer size setting (Settings > Accessibility > Mouse pointer): 32 is the default, 1.0."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Cursors") as k:
            return max(16, min(256, int(winreg.QueryValueEx(k, "CursorBaseSize")[0]))) / 32.0
    except Exception:
        return 1.0


def scale_for(hwnd=0):
    """Size of the pointer and the bar = the size of the USER'S OWN Windows pointer on that window's screen: the DPI scale (1.0 = 96 dpi,
    1.5 = 144 dpi: the same factor Windows gives its pointer on that screen) times the pointer size they chose in Windows (default 1.0).
    Never the size of the screen or of the window."""
    try:
        dpi = _u.GetDpiForWindow(hwnd) if hwnd else _u.GetDpiForSystem()
        return max(0.75, min(3.0, (dpi or 96) / 96.0 * _pointer_base()))
    except Exception:
        return 1.0


def line_bar(line_h, s):
    """Height of the typing bar when the REAL height of the text line is known (the editor says it): the bar is as tall as the text it follows,
    so it grows and shrinks with the font. line_h is already in screen pixels."""
    return int(round(max(10 * s, min(64 * s, line_h * 0.95))))


def caret_height(element_h, s):
    """Height of the typing bar: that of one line of text, NOT of the element (a whole Word page is not one line).
    If the element is one line (a field, a cell) the bar is ~70% of it; if it is large, a normal line."""
    one_line = 22 * s
    h = 0.7 * element_h if 0 < element_h <= 56 * s else one_line
    return int(round(max(15 * s, min(40 * s, h))))


# The accent follows the client: Claude's orange, Codex's cyan (PC_CONTROL_CLIENT is set by each client's registration);
# PC_CONTROL_ACCENT=orange|cyan forces one. Each has the same adaptation to the background, and a contrasting colour for a background
# that is already that colour (so the cursor never gets lost in it).
ACCENTS = {
    "orange": {"base": (255, 122, 26), "dark": (255, 140, 44), "mid": (255, 106, 0), "light": (238, 90, 0), "alt": (0, 132, 255),
               "clash": lambda r, g, b: r > 190 and 60 < g < 190 and b < 110},
    "cyan": {"base": (0, 229, 255), "dark": (40, 235, 255), "mid": (0, 200, 235), "light": (0, 150, 190), "alt": (255, 106, 0),
             "clash": lambda r, g, b: r < 120 and g > 160 and b > 170},
}


def accent():
    forced = envvars.get("ACCENT", "").strip().lower()
    if forced in ACCENTS:
        return ACCENTS[forced]
    colour = brand.BRANDS[brand.client()][1]
    return ACCENTS[colour] if colour in ACCENTS else _accent_from(brand.BRANDS[brand.client()][3])


def _accent_from(base):
    """The same adaptation as the hand-tuned accents, for any client colour: lighter on dark, deeper on light, another hue on itself."""
    mix = lambda to, k: tuple(round(c + (to - c) * k) for c in base)
    return {"base": base, "dark": mix(255, .18), "mid": base, "light": mix(0, .18),
            "alt": (255, 106, 0) if base[2] > base[0] else (0, 132, 255),
            "clash": lambda r, g, b: abs(r - base[0]) + abs(g - base[1]) + abs(b - base[2]) < 120}


def accent_base():
    return accent()["base"]


def palette_for(bg):
    """(fill, edge) that looks good over a mean background (r, g, b), or None if unknown. Adapts to the background."""
    a = accent()
    if not bg:
        return a["base"], WHITE
    r, g, b = bg
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if a["clash"](r, g, b):                            # the background is already the accent colour: the hue is changed so it does not get lost
        return a["alt"], WHITE
    if lum < 100:
        return a["dark"], WHITE                        # dark background: vivid accent with a light edge
    if lum < 185:
        return a["mid"], WHITE
    return a["light"], DARK                            # light background: intense accent with a dark edge


# ---------- drawing ----------
def _bgra(im, alpha=255):
    """RGBA image -> BGRA bytes with premultiplied alpha (what UpdateLayeredWindow asks for)."""
    a = np.asarray(im.resize((SIZE, SIZE), Image.LANCZOS)).astype(np.uint16)
    al = a[..., 3:4]
    rgb = (a[..., :3] * al // 255)[..., ::-1]
    return np.concatenate([rgb, al], axis=2).astype(np.uint8).tobytes()


def _canvas():
    im = Image.new("RGBA", (SIZE * SS, SIZE * SS), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def _premul(im):
    """RGBA image -> premultiplied BGRA bytes (what UpdateLayeredWindow asks for)."""
    a = np.asarray(im).astype(np.uint16); al = a[..., 3:4]
    return np.concatenate([(a[..., :3] * al // 255)[..., ::-1], al], axis=2).astype(np.uint8).tobytes()


def render_arrow(s=1.0, ring=0, pal=None):
    """The pointer (a closed dart, tip at the hotspot). ring = 0 (no click) or 1..12: the click, an expanding ring while the pointer darkens a
    little and recovers. `pal` = (fill, edge) from palette_for: colour and edge both follow the background."""
    return _premul(visuals.pointer(SIZE, SIZE, HOT, HOT, s, pal or (accent_base(), WHITE), ring))


def render_caret(h, s=1.0, pal=None):
    """The typing bar: a soft capsule as tall as one line, STEADY (does not blink)."""
    return _premul(visuals.caret(SIZE, SIZE, HOT, HOT, h, s, pal or (accent_base(), WHITE)))


def render_note(text, s=1.0, max_w=470):
    """Notice: [NOTICE] a short title / the whole message in muted lines, translucent, centred drawing with a soft shadow margin.
    Returns (premultiplied BGRA bytes, width, height)."""
    from . import brand
    from .ui_text import T
    im = visuals.note(T("chip"), brand.text(T("notice_title")), str(text).strip(), s * 0.82, (accent_base(), WHITE), max_w=min(max_w, 440))
    return _premul(im), im.width, im.height


def render_mark(w, h, label="", s=1.0, pal=None, above=False):
    """An outline drawn AROUND a w x h element (it does not cover it): a circle for a small squarish element, a rounded rectangle for the rest,
    with a faint tint inside, a glow outside and an optional label docked on its top edge. Returns (premultiplied BGRA bytes, width, height,
    x offset, y offset of the element inside the drawing)."""
    im, ox, oy = visuals.mark(max(1, w), max(1, h), label, s, pal or (accent_base(), WHITE), above)
    return _premul(im), im.width, im.height, ox, oy


def _region(owner, rel):
    """Grayscale picture of the INSIDE of the marked element, taken from the WINDOW's own pixels (PrintWindow): it is right even if
    other windows cover it, and the outline (drawn around the element, in another window) is never in it."""
    import win32gui
    from .core import grab
    l, t, r, b = rel
    if r - l < 6 or b - t < 6 or not owner:
        return None
    try:
        img = grab(owner, win32gui.GetWindowRect(owner))
        if img is None:
            return None
        crop = img[max(0, t + 2):max(0, b - 2), max(0, l + 2):max(0, r - 2)]
        return crop.mean(axis=2).astype(np.int16) if crop.size else None
    except Exception:
        return None


def mark_clicked(M, d):
    """True if the user is pressing a mouse button inside the outline (its margin, line and halo). Called on EVERY frame, so even a quick
    click is caught. It only READS the mouse position and button state: nothing is moved or pressed."""
    l, t, r, b = M["rect"]; l, t, r, b = l + d[0], t + d[1], r + d[0], b + d[1]
    pad = 14 * M.get("s", 1.0)                                       # the whole outline (margin + line + halo), not only the element inside it
    u = ctypes.windll.user32
    if not (u.GetAsyncKeyState(0x01) & 0x8000 or u.GetAsyncKeyState(0x02) & 0x8000):
        return False
    pt = wt.POINT(); u.GetCursorPos(ctypes.byref(pt))
    return l - pad <= pt.x <= r + pad and t - pad <= pt.y <= b + pad and _owner_under(M.get("owner"), (pt.x, pt.y))


def _owner_under(owner, pt):
    """True if the window the user is really pointing at, at screen point `pt`, is the one the outline belongs to (or its Store-app frame).
    Otherwise a click on whatever else lies over that part of the screen would count as "they did it". The outline itself is click-through."""
    if not owner:
        return True
    import win32gui
    try:
        top = u_root(win32gui.WindowFromPoint(pt))
        mine = u_root(owner)
        if top in (owner, mine):
            return True
        title = win32gui.GetWindowText(owner)
        return bool(title) and win32gui.GetWindowText(top) == title             # a Store app: the content window is hosted in a frame with the same title
    except Exception:
        return True


def u_root(h):
    return _u.GetAncestor(h, 2) or h


def mark_done(M, d):
    """True when what is inside the marked element changed clearly for a moment (a menu opened, the page changed): the user did it."""
    now = time.time()
    cur = _region(M["owner"], M["rel"])
    if cur is None:
        return False
    if M["base"] is None or M["base"].shape != cur.shape or now - M["t_shown"] < 1.5:
        M["base"] = cur; return False                                    # the window may still be painting: the reference settles first
    changed = float((np.abs(cur - M["base"]) > 40).mean()) > 0.04      # its content changed (text, a menu, a new page), not just a tint
    if not changed:
        M["changed_since"] = None; return False
    M["changed_since"] = M["changed_since"] or now
    return now - M["changed_since"] >= 0.35                              # a passing hover flash does not count


# ---------- Win32 ----------
class _BMI(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

class _BLEND(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_ubyte)]


class ClaudeCursor:
    def __init__(self):
        self.q = queue.Queue()
        self.thread = None
        self.ready = threading.Event()
        self.hwnds = {}                               # layer -> hwnd of its window ("pointer", "caret", "note")
        self.mark_result = None                       # (token, why) when the last circle went away; wait_for reads it

    @property
    def hwnd(self):
        return self.hwnds.get("pointer", 0)

    # -- API (callable from any thread) --
    def pointer(self, x, y, click=False, ms=320, scale=1.0, owner=0):
        """Move the orange pointer to (x, y) on screen along a smooth curve and, if click, mark the click with a ring. Afterwards it stays
        at rest, visible. owner = the window it acts on: the cursor is isolated to it.
        Returns an Event set the moment the pointer ARRIVES (at once if it is not visible): the action waits for it, so the click
        happens when, and only when, the pointer is on the target."""
        ev = threading.Event()
        self._ensure(); self.q.put(("pointer", int(x), int(y), click, ms / speed(), float(scale), int(owner), ev))
        return ev

    def caret(self, x, y, h=22, hold=None, scale=1.0, owner=0):
        """Put the typing bar at (x, y) (vertical centre, h px high). It slides there and stays at rest, visible.
        Returns an Event set when the bar has ARRIVED (at once if it is not visible)."""
        ev = threading.Event()
        self._ensure(); self.q.put(("caret", int(x), int(y), int(h), float(scale), int(owner), ev))
        return ev

    def note(self, text, x, y, hold=10.0, scale=1.0, owner=0, vcenter=False):
        """Notice for the user, centred on x with its top edge at y (vcenter: centred on y too). Lasts `hold` seconds."""
        from . import brand
        self._ensure(); self.q.put(("note", brand.text(str(text)), int(x), int(y), float(hold), float(scale), int(owner), bool(vcenter)))

    def mark(self, rect, label="", hold=10.0, scale=1.0, owner=0):
        """Draw an orange outline (circle or rounded rectangle) around rect = (left, top, right, bottom) on screen, with an optional label, for `hold` seconds: to SHOW the
        user where something is (nothing is clicked). It follows its window if the user moves it."""
        self._ensure()
        self._mark_seq = getattr(self, "_mark_seq", 0) + 1
        self.mark_result = None                                   # (token, "clicked" | "changed" | "timeout"): set when the circle goes away
        from . import brand
        self.q.put(("mark", tuple(int(v) for v in rect), brand.text(str(label)), float(hold), float(scale), int(owner), self._mark_seq))
        return self._mark_seq

    def hide_note(self):
        if self.thread and self.thread.is_alive():
            self.q.put(("hide_note",))

    def hide(self):
        """Remove the three layers instantly and forget their state."""
        if self.thread and self.thread.is_alive():
            self.q.put(("hide",))

    def _ensure(self):
        if not (self.thread and self.thread.is_alive()):
            self.ready.clear()
            self.thread = threading.Thread(target=self._run, name="pc-control-cursor", daemon=True)
            self.thread.start()
        self.ready.wait(5)

    # -- own thread: creates the windows, animates them and pumps their messages --
    def _run(self):
        import win32api, win32con, win32event, win32gui
        u, g = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32", use_last_error=True)
        u.GetDC.restype = wt.HDC; g.CreateCompatibleDC.restype = wt.HDC; g.CreateCompatibleDC.argtypes = [wt.HDC]
        g.CreateDIBSection.restype = wt.HBITMAP
        g.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(_BMI), wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
        g.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]; g.SelectObject.restype = wt.HGDIOBJ
        g.DeleteObject.argtypes = [wt.HGDIOBJ]
        g.GetPixel.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]; g.GetPixel.restype = wt.COLORREF
        u.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE), wt.HDC,
                                          ctypes.POINTER(wt.POINT), wt.COLORREF, ctypes.POINTER(_BLEND), wt.DWORD]
        u.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_void_p]; u.SetWindowLongPtrW.restype = ctypes.c_void_p
        hdc_screen = u.GetDC(None)

        wc = win32gui.WNDCLASS(); wc.lpszClassName = "PC-Control-Overlay"; wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpfnWndProc = lambda h, m, w, l: win32gui.DefWindowProc(h, m, w, l)
        try: win32gui.RegisterClass(wc)
        except Exception: pass

        class Win:
            """A transparent overlay window (one layer). Born unactivated and off-screen."""
            def __init__(self, title):
                self.h = win32gui.CreateWindowEx(EX, "PC-Control-Overlay", title, 0x80000000, -3000, -3000, 8, 8, 0, 0, wc.hInstance, None)
                self.memdc = g.CreateCompatibleDC(hdc_screen); self.dib = None; self.size = (0, 0)
                self.shown = False; self.owner = 0; self.last = None

            def set_owner(self, o):
                if self.owner != o:                                      # GWLP_HWNDPARENT on a top-level window = owner
                    u.SetWindowLongPtrW(self.h, -8, o or None); self.owner = o

            def present(self, x, y, data, w, h, alpha):
                if self.size != (w, h):                                  # each layer has its own canvas, the size of what it draws
                    bmi = _BMI(ctypes.sizeof(_BMI), w, -h, 1, 32, 0, w * h * 4, 0, 0, 0, 0); bits = ctypes.c_void_p()
                    hbm = g.CreateDIBSection(self.memdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
                    old = g.SelectObject(self.memdc, hbm)
                    if self.dib: g.DeleteObject(self.dib[0])
                    self.dib, self.size, self.last = (hbm, bits), (w, h), None
                if self.last is not data:
                    ctypes.memmove(self.dib[1], data, w * h * 4); self.last = data
                pt, sz, src = wt.POINT(int(x), int(y)), wt.SIZE(w, h), wt.POINT(0, 0)
                u.UpdateLayeredWindow(self.h, hdc_screen, ctypes.byref(pt), ctypes.byref(sz), self.memdc, ctypes.byref(src), 0,
                                      ctypes.byref(_BLEND(0, 0, max(0, min(255, int(alpha))), 1)), 2)             # ULW_ALPHA
                if not self.shown:
                    win32gui.ShowWindow(self.h, 4); self.shown = True                                               # SW_SHOWNOACTIVATE: does not activate
                    self.above_owner(); self.z_t = time.time()
                elif self.owner and time.time() - getattr(self, "z_t", 0) > 0.2:
                    self.z_t = time.time()                                       # something re-stacked the windows: back right above its app
                    if u.GetWindow(self.owner, 3) != self.h:
                        self.above_owner()

            def above_owner(self):
                """Right above its window in the stacking order (not above the user's other windows), never activated."""
                if not self.owner:
                    return
                # An always-on-top app (mini Calculator, Sticky Notes, a call window): a normal overlay can never be above it, so the
                # overlay joins the topmost band too; for a normal app it leaves that band (it must not float over the user's windows).
                top = bool(win32gui.GetWindowLong(self.owner, -20) & 0x8)                                          # WS_EX_TOPMOST
                mine = bool(win32gui.GetWindowLong(self.h, -20) & 0x8)
                if top != mine:
                    u.SetWindowPos(self.h, -1 if top else -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)               # HWND_TOPMOST / NOTOPMOST
                prev = u.GetWindow(self.owner, 3)                                                                  # GW_HWNDPREV: the window just above it
                while prev and prev == self.h:
                    prev = u.GetWindow(prev, 3)
                if top and prev and not (win32gui.GetWindowLong(prev, -20) & 0x8):
                    prev = 0                                                                                       # nothing topmost above it: the very top
                u.SetWindowPos(self.h, prev or 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)                          # NOSIZE | NOMOVE | NOACTIVATE

            def hide(self):
                if self.shown:
                    win32gui.ShowWindow(self.h, 0); self.shown = False

        wins = {k: Win(t) for k, t in TITLES.items()}
        for k, w in wins.items(): self.hwnds[k] = w.h

        def new_layer(): return {"on": False, "owner": 0, "a": 0.0, "closing": False, "dirty": True, "bg": None, "bg_t": 0.0, "bg_at": None, "pal": None}
        P, C, N, M = new_layer(), new_layer(), new_layer(), new_layer()
        M.update(until=0.0, data=None)
        P.update(pos=None, frm=(0, 0), to=(0, 0), t0=0.0, dur=0.3, travel=False, click=False, ring_t0=0.0, s=1.0)
        C.update(pos=None, to=(0, 0), h=22, s=1.0, frm=(0, 0), t0=0.0, dur=0.2)
        N.update(until=0.0, data=None, s=1.0)
        cache = {}

        def sample_bg(x, y, pts):
            """Mean colour of the surrounding background (points OUTSIDE the drawing, so it does not measure itself)."""
            rs = gs = bs = n = 0
            for dx, dy in pts:
                c = g.GetPixel(hdc_screen, int(x + dx), int(y + dy))
                if c in (0xFFFFFFFF, -1): continue
                rs += c & 0xFF; gs += (c >> 8) & 0xFF; bs += (c >> 16) & 0xFF; n += 1
            return (rs / n, gs / n, bs / n) if n else None

        def refresh_palette(L, x, y, pts, now):
            # GetPixel on the composed screen costs milliseconds per call: sampling 8 points on every frame of a travel made the
            # animation late (464 ms for a 300 ms move) and slower on slower PCs. While travelling, the colour is kept; it is
            # sampled again on arrival and every 0.4 s at rest.
            if L.get("travel") and L["pal"] is not None:
                return
            moved = L["bg_at"] is None or abs(x - L["bg_at"][0]) + abs(y - L["bg_at"][1]) > 40
            if moved or now - L["bg_t"] > 0.4:
                bg = sample_bg(x, y, pts); L["bg_t"], L["bg_at"] = now, (x, y)
                pal = palette_for(bg)
                if pal != L["pal"]:
                    L["pal"] = pal; L["dirty"] = True

        def origin(o):
            try:
                rc = win32gui.GetWindowRect(o); return (rc[0], rc[1])
            except Exception:
                return None

        def reset_all():
            for L in (P, C, N, M):
                L["on"] = False; L["a"] = 0.0
                if L.get("arrived") is not None:
                    L["arrived"].set(); L["arrived"] = None
            for w in wins.values(): w.hide()

        self.ready.set()
        fine_timer = [False]
        last = time.time()
        while True:
            win32gui.PumpWaitingMessages()
            now = time.time(); dt = max(0.001, min(0.1, now - last)); last = now
            # ---- commands ----
            try:
                while True:
                    cmd = self.q.get_nowait()
                    if cmd[0] == "pointer":
                        _, x, y, click, ms, s, own, ev = cmd
                        if P.get("arrived") is not None:
                            P["arrived"].set()                                       # a newer move replaces it: never leave a waiter hanging
                        P["arrived"] = ev
                        fresh = (not P["on"]) or P["owner"] != own or P["pos"] is None
                        P.update(on=True, owner=own, s=s, to=(x, y), click=click, dur=max(ms, 1) / 1000.0, t0=now, closing=False, travel=True, dirty=True)
                        if fresh:
                            P["frm"] = (x - 60 * s, y + 40 * s); P["a"] = 0.0           # entrance: arrives from one side, fading in
                        else:
                            P["frm"] = P["pos"]
                        wins["pointer"].set_owner(own); P["org"] = origin(own) if own else None
                        P["t_cmd"] = now; P["close_at"] = None
                        if C["on"]: C["close_at"] = max(now, C.get("t_cmd", 0.0) + LINGER)      # only ONE at a time, but the bar does not disappear before LINGER
                    elif cmd[0] == "caret":
                        _, x, y, hh, s, own, ev = cmd
                        if C.get("arrived") is not None:
                            C["arrived"].set()
                        C["arrived"] = ev
                        fresh = (not C["on"]) or C["owner"] != own or C["pos"] is None
                        frm = C["pos"] if (C["pos"] is not None and not fresh) else (x, y)
                        dist = abs(x - frm[0]) + abs(y - frm[1])
                        C.update(on=True, owner=own, s=s, h=hh, to=(x, y), closing=False, dirty=True, frm=frm, t0=now,
                                 dur=max(0.07, min(0.17, 0.28 * dist / max(s, 0.5) / 1000.0)) * 3.0 / caret_speed())   # as in Claude in Chrome: 70-170 ms by distance
                        if fresh: C["pos"] = (x, y); C["a"] = 0.0                       # entrance: fades in
                        wins["caret"].set_owner(own); C["org"] = origin(own) if own else None
                        C["t_cmd"] = now; C["close_at"] = None
                        if P["on"]: P["close_at"] = max(now, P.get("t_cmd", 0.0) + LINGER)
                    elif cmd[0] == "note":
                        _, text, x, y, hold, s, own, vc = cmd
                        data, nw, nh = render_note(text, s)
                        N.update(on=True, owner=own, until=now + hold, data=(data, nw, nh, x - nw // 2, y - (nh // 2 if vc else 0)), closing=False, dirty=True, a=0.0)
                        wins["note"].set_owner(own); N["org"] = origin(own) if own else None
                    elif cmd[0] == "mark":
                        _, (l, t, r, b), label, hold, s, own, M_token = cmd
                        floor = win32gui.GetWindowRect(own)[3] if own and win32gui.IsWindow(own) else _u.GetSystemMetrics(1)
                        data, mw, mh, ex, ey = render_mark(max(1, r - l), max(1, b - t), label, s, above=b + 34 * s > floor)
                        wo = origin(own) if own else (0, 0)
                        M.update(on=True, owner=own, until=now + hold, data=(data, mw, mh, l - ex, t - ey), closing=False, dirty=True, a=0.0,
                                 rect=(l, t, r, b), rel=(l - wo[0], t - wo[1], r - wo[0], b - wo[1]) if wo else (0, 0, 0, 0),
                                 base=None, t_shown=now, changed_since=None, next_check=now + 0.5, s=s, token=M_token)
                        wins["mark"].set_owner(own); M["org"] = origin(own) if own else None
                    elif cmd[0] == "hide_note":
                        N["closing"] = True
                    elif cmd[0] == "hide":
                        reset_all()
            except queue.Empty:
                pass

            # ---- each layer: continuous visibility, fade and drawing ----
            for name, L in (("pointer", P), ("caret", C), ("note", N), ("mark", M)):
                if not L["on"]:
                    continue
                w, o = wins[name], L["owner"]
                if name in ("note", "mark") and now > L["until"]:
                    if name == "mark" and not L["closing"]:
                        self.mark_result = (L.get("token"), "timeout")
                    L["closing"] = True
                if name == "mark" and not L["closing"] and L["a"] > 0 and mark_clicked(L, L.get("d", (0, 0))):
                    self.mark_result = (L.get("token"), "clicked")
                    L["closing"] = True                                    # the user clicked inside the circle: job done
                if name == "mark" and not L["closing"] and now >= L["next_check"]:
                    L["next_check"] = now + 0.25
                    if mark_done(L, L.get("d", (0, 0))):                   # what is inside it changed: the user did it
                        self.mark_result = (L.get("token"), "changed")
                        L["closing"] = True
                if L.get("close_at") and now >= L["close_at"]:
                    L["closing"] = True; L["close_at"] = None
                alive = bool(win32gui.IsWindow(o)) if o else True
                iconic = bool(o and alive and win32gui.IsIconic(o)); vis = bool(not o or (alive and win32gui.IsWindowVisible(o)))
                on_user = user_is_on(o) if o else True
                hide_now = should_hide(mode(), alive, iconic, vis, on_user)
                if hide_now and L.get("arrived") is not None:              # nobody can see it: the action does not wait for it
                    L["arrived"].set(); L["arrived"] = None
                resting = (name == "pointer" and not P["travel"] and not P["ring_t0"] and now - P.get("t_cmd", now) > REST_AFTER) or \
                          (name == "caret" and C["pos"] == C["to"] and now - C.get("t_cmd", now) > REST_AFTER)       # the idle bar dims like the idle pointer
                want = 0.0 if (hide_now or L["closing"]) else (255.0 * REST_ALPHA if resting else 255.0)
                step = 255.0 * dt * (caret_speed() if name == "caret" else speed()) / (FADE_IN if want > L["a"] else FADE_OUT)
                a2 = min(want, L["a"] + step) if want > L["a"] else max(want, L["a"] - step)
                if a2 != L["a"]:
                    L["a"] = a2; L["dirty"] = True
                if L["a"] <= 0.0:
                    w.hide(); L["last_shown"] = False
                    if L.get("arrived") is not None:
                        L["arrived"].set(); L["arrived"] = None
                    if (o and not alive) or L["closing"]:                  # the app closed (or the notice ended): the layer disappears completely
                        L["on"] = False; L["closing"] = False
                        if o and not alive: w.set_owner(0)
                    continue
                dx = dy = 0                                                # the window moved: the cursor goes with it (position relative to the app)
                if o and alive and not iconic and L.get("org"):
                    cur = origin(o)
                    if cur: dx, dy = cur[0] - L["org"][0], cur[1] - L["org"][1]
                if (dx, dy) != L.get("d", (0, 0)):
                    L["d"] = (dx, dy); L["dirty"] = True
                if name == "pointer":
                    if P["travel"]:
                        p = min(1.0, (now - P["t0"]) / P["dur"]); e = glide(p)                      # gentle start, slows down on arrival
                        (x0, y0), (x1, y1) = P["frm"], P["to"]
                        mx, my = (x0 + x1) / 2 + (y0 - y1) * 0.12, (y0 + y1) / 2 + (x1 - x0) * 0.12           # curve like a real hand
                        P["pos"] = ((1 - e) ** 2 * x0 + 2 * (1 - e) * e * mx + e ** 2 * x1, (1 - e) ** 2 * y0 + 2 * (1 - e) * e * my + e ** 2 * y1)
                        P["dirty"] = True
                        if p >= 1.0:
                            P["travel"] = False
                            if P["click"]: P["ring_t0"] = now
                            if P.get("arrived") is not None:
                                P["arrived"].set(); P["arrived"] = None              # on the target NOW: the click goes out
                    ring = 0
                    if P["ring_t0"] and now - P["ring_t0"] < RING_S:
                        ring = 1 + int((now - P["ring_t0"]) / RING_S * 11); P["dirty"] = True
                    elif P["ring_t0"]:
                        P["ring_t0"] = 0.0; P["dirty"] = True
                    x, y = P["pos"]; s = P["s"]
                    refresh_palette(P, x + dx, y + dy, [(ex * s, ey * s) for ex, ey in ((-34, -34), (0, -38), (34, -34), (-38, 0), (38, 0), (-34, 34), (0, 38), (34, 34))], now)
                    if not P["dirty"]: continue
                    k = ("a", round(s * 20), ring, P["pal"])
                    if k not in cache: cache[k] = render_arrow(s, ring, P["pal"])
                    off = (1 - L["a"] / 255.0) * 14 * s if want == 0.0 else 0.0                          # exit: fades out, drifting a little
                    w.present(x - HOT + off + dx, y - HOT + off * 0.7 + dy, cache[k], SIZE, SIZE, L["a"]); P["dirty"] = False
                elif name == "caret":
                    (cx, cy), (tx, ty) = C["pos"], C["to"]
                    if C["pos"] != C["to"]:                                                                # glides to its place (no jumping), same time-based curve as the pointer
                        p = min(1.0, (now - C["t0"]) / max(C["dur"], 0.001)); (fx, fy) = C["frm"]
                        e = glide(p); C["pos"] = (fx + (tx - fx) * e, fy + (ty - fy) * e) if p < 1.0 else (tx, ty); C["dirty"] = True
                    if abs(tx - C["pos"][0]) + abs(ty - C["pos"][1]) <= 3 and C.get("arrived") is not None:
                        C["arrived"].set(); C["arrived"] = None                                          # at the field: the typing goes out
                    x, y = C["pos"]; s, hh = C["s"], C["h"]
                    C["travel"] = C["pos"] != C["to"]                      # while gliding the colour is kept (sampling the screen per frame made the bar jerky)
                    refresh_palette(C, x + dx, y + dy, [(-20 * s, -hh / 2), (-20 * s, 0), (-20 * s, hh / 2), (20 * s, -hh / 2), (20 * s, 0), (20 * s, hh / 2)], now)
                    if not C["dirty"]: continue
                    k = ("c", round(s * 20), hh, C["pal"])
                    if k not in cache: cache[k] = render_caret(hh, s, C["pal"])
                    w.present(x - HOT + dx, y - HOT + dy, cache[k], SIZE, SIZE, L["a"]); C["dirty"] = False
                else:                                                                              # note and mark: a fixed drawing
                    if not L["dirty"]: continue
                    data, nw, nh, nx, ny = L["data"]
                    w.present(nx + dx, ny + dy, data, nw, nh, L["a"]); L["dirty"] = False
            # NOT time.sleep: this thread owns the overlay windows, which live in the same process as the UI Automation client that
            # walks the app's tree (they are owned by it, so the walk asks them too). A sent message waits until this thread looks at
            # its queue, so each wait here was added to EVERY query: the walk took 2.2x longer (783 ms vs 357 ms). A message wait
            # answers them at once.
            busy = bool(P["on"] or C["on"] or N["on"] or M["on"])
            if busy != fine_timer[0]:
                fine_timer[0] = busy                                                              # 15.6 ms ticks made frames arrive uneven (jerky); 1 ms only while shown
                try: (_winmm.timeBeginPeriod if busy else _winmm.timeEndPeriod)(1)
                except Exception: pass
            win32event.MsgWaitForMultipleObjects([], False, 8 if (P["on"] or C["on"] or N["on"] or M["on"]) else 50, win32con.QS_ALLINPUT)


CURSOR = ClaudeCursor()
