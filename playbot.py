"""Play bot: drive Lionheart for a scripted test, so a change can be checked without a person at the keyboard.

It launches the game, injects mouse and keyboard input the way a player's hardware would (`SendInput`, scan codes, since
the game reads DirectInput), captures the screen to PNG for a person or an agent to look at, and leaves the result in a
save for the save tools to read. It takes over the mouse and keyboard while it runs.

    python playbot.py shot out.png            # capture the screen now
    python playbot.py launch                  # start the game (movies skipped) and wait for its window
    python playbot.py click X Y               # left click at screen pixel X, Y
    python playbot.py key NAME                # tap a key: F1..F12, ESC, ENTER, SPACE, a letter or digit
    python playbot.py quit                    # end the game process
    python playbot.py saves                   # the bot's saves, from the ledger (see below)
    python playbot.py saves keep NAME [SECTION]   # keep NAME as a base for a QA section (e.g. PY, BC)
    python playbot.py saves expire SECTION    # that section is done: its bases may go at the next prune
    python playbot.py saves prune [--yes]     # delete every ledger save not kept; lists only, without --yes

**The save ledger** (`playbot_saves.json`, beside this file). Every save `save()` makes is recorded with its run and
file time. A prune deletes only recorded saves whose file is unchanged since the bot wrote it, so a player's save, or
one the player later wrote over under the same name, is never touched. 183 unrecorded bot saves (2.1 GB) had piled up
by 2026-12-17; prune at the end of a bot session, when the game is closed.

A test is a sequence of these, usually from a script that imports this module.
"""
import ctypes
import ctypes.wintypes as wt
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

GAME = Path(r"C:\Program Files (x86)\GOG Galaxy\Games\Lionheart - Legacy of the Crusader")
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
user32.SetProcessDPIAware()

# ---------------------------------------------------------------- input
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0001, 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_ABSOLUTE = 0x0008, 0x0010, 0x8000
KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE, KEYEVENTF_EXTENDEDKEY = 0x0002, 0x0008, 0x0001


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def _send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    n = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if n != len(inputs):
        raise OSError("SendInput sent %d of %d (error %d)" % (n, len(inputs), ctypes.get_last_error()))


# ---------------------------------------------------------------- the person at the PC
# A run takes minutes and owns the mouse and keyboard, so it says out loud where it is: a rising chime at the start, three
# rising notes when it finishes, two low buzzes when it gives up, and a line per step in playbot.log. It gives up by
# itself when its time limit passes, or the moment the person moves the mouse: the cursor is checked before every
# action against where the bot last put it, so taking the mouse back is the way to stop it, and it never fights you.
import threading
import winsound

LOG = Path(__file__).resolve().parent / "playbot.log"
_last_cursor = None
_deadline = None
_run_name = None


class Stopped(Exception):
    """The run ended early: the person took the mouse, or the time limit passed."""


class _POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


def cursor():
    p = _POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def log(msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def _check():
    """Stop if the person has moved the mouse since the bot last placed it, or the run is out of time."""
    if _last_cursor is not None:
        x, y = cursor()
        if abs(x - _last_cursor[0]) > 25 or abs(y - _last_cursor[1]) > 25:
            raise Stopped("the mouse moved: you have it back")
    if _deadline is not None and time.time() > _deadline:
        raise Stopped("over the time limit")


def wait(seconds):
    """Sleep, still watching for the person and the time limit."""
    end = time.time() + seconds
    while time.time() < end:
        _check()
        time.sleep(min(0.25, max(0, end - time.time())))


def chime(kind):
    notes = {"start": [(660, 150), (880, 220)], "done": [(880, 150), (1100, 150), (1320, 300)],
             "stopped": [(330, 450), (0, 120), (330, 450)]}[kind]
    for f, ms in notes:
        winsound.Beep(f, ms) if f else time.sleep(ms / 1000)


MIN_FREE_MB = 3000


class LowMemory(RuntimeError):
    pass


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def free_memory_mb():
    """Available physical memory, in MB."""
    m = _MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(m)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.ullAvailPhys // (1024 * 1024)


class run:
    """A test run: `with playbot.run("herald walks up", minutes=6): ...`. Chimes at the start and end, logs, and on any
    failure or a stop closes the game so it is never left half-driven."""

    def __init__(self, name, minutes=5, min_free_mb=MIN_FREE_MB):
        self.name, self.minutes, self.min_free_mb = name, minutes, min_free_mb

    def __enter__(self):
        global _deadline, _last_cursor
        free = free_memory_mb()
        if free < self.min_free_mb:
            log("NOT STARTED %s: %d MB free, %d needed -- the game and the screen grabs need room, and a run started "
                "short was killed by Windows mid-test (2026-12-10); close something or wait for Windows Update"
                % (self.name, free, self.min_free_mb))
            raise LowMemory("%d MB free, %d needed" % (free, self.min_free_mb))
        global _run_name
        _deadline = time.time() + self.minutes * 60
        _last_cursor = None
        _run_name = self.name
        log("START %s -- hands off the mouse and keyboard for up to %d min; end: three rising notes, stop: two low buzzes"
            % (self.name, self.minutes))
        chime("start")
        return self

    def __exit__(self, kind, err, tb):
        global _deadline, _last_cursor
        global _run_name
        _deadline, _last_cursor, _run_name = None, None, None
        if kind is None:
            log("DONE %s" % self.name)
            chime("done")
            return False
        log("STOPPED %s: %s" % (self.name, err if kind is Stopped else "%s: %s" % (kind.__name__, err)))
        if kind is not Stopped:       # what the screen showed when it failed (not after a stop: that is your screen)
            try:
                shots = Path(__file__).resolve().parent / "playbot_shots"
                shots.mkdir(exist_ok=True)
                p = shots / (time.strftime("%H%M%S_") + "failed.png")
                w, h, rgb = _grab_raw()
                png(str(p), w, h, rgb, 2)
                log("  the screen at the failure: " + p.name)
            except Exception as e:
                log("  no failure screenshot: %s" % e)
        quit_game()
        chime("stopped")
        return kind is Stopped


def step(msg):
    _check()
    log("  " + msg)


def _ensure_focus():
    """Every input goes to the game: bring it back first if it has lost the foreground (and so minimised), unless the
    person has taken the mouse, in which case the run stops instead of pulling the game back over their work."""
    _check()
    hwnd = game_window() if "game_window" in globals() else None
    if hwnd and user32.IsIconic(hwnd):
        focus()


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def move(x, y):
    global _last_cursor
    w, h = screen_size()
    mi = MOUSEINPUT(int(x * 65535 / (w - 1)), int(y * 65535 / (h - 1)), 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, 0)
    _send(INPUT(INPUT_MOUSE, _U(mi=mi)))
    time.sleep(0.02)
    _last_cursor = cursor()


def click(x, y, button="left", hold=0.15):
    _ensure_focus()
    down, up = (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP) if button == "left" else (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)
    move(x, y)
    time.sleep(0.25)
    _send(INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, 0, down, 0, 0))))
    time.sleep(hold)
    _send(INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, 0, up, 0, 0))))


SCAN = {"ESC": 0x01, "ENTER": 0x1C, "SPACE": 0x39, "TAB": 0x0F, "BACKSPACE": 0x0E,
        **{"F%d" % i: 0x3A + i for i in range(1, 11)}, "F11": 0x57, "F12": 0x58,
        **dict(zip("1234567890", range(0x02, 0x0C))),
        **dict(zip("QWERTYUIOP", range(0x10, 0x1A))), **dict(zip("ASDFGHJKL", range(0x1E, 0x27))),
        **dict(zip("ZXCVBNM", range(0x2C, 0x33))), "SHIFT": 0x2A, "CTRL": 0x1D, "ALT": 0x38}


def click_holding(x, y, held, button="left"):
    """Click with a key held down, as a player holds Shift to attack where they stand."""
    _ensure_focus()
    sc = SCAN[held.upper()]
    _send(INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0, sc, KEYEVENTF_SCANCODE, 0, 0))))
    time.sleep(0.15)
    try:
        click(x, y, button)
    finally:
        time.sleep(0.1)
        _send(INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0, sc, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0, 0))))


def key(name, hold=0.08):
    _ensure_focus()
    sc = SCAN[name.upper()]
    _send(INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0, sc, KEYEVENTF_SCANCODE, 0, 0))))
    time.sleep(hold)
    _send(INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0, sc, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0, 0))))


# ---------------------------------------------------------------- screen
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def grab():
    """(width, height, RGB bytes) of the whole primary screen, with the game brought to the front first."""
    _ensure_focus()
    return _grab_raw()


def _grab_raw():
    w, h = screen_size()
    hdc = user32.GetDC(0)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    gdi32.BitBlt(mem, 0, 0, w, h, hdc, 0, 0, 0x00CC0020 | 0x40000000)   # SRCCOPY | CAPTUREBLT
    bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(0, hdc)
    raw = buf.raw
    rgb = bytearray(w * h * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = raw[2::4], raw[1::4], raw[0::4]
    return w, h, bytes(rgb)


def png(path, w, h, rgb, scale=1):
    """Write RGB to PNG, optionally downscaled by an integer factor so it is cheap to look at."""
    if scale > 1:
        w2, h2 = w // scale, h // scale
        rows = []
        for y in range(h2):
            line = rgb[(y * scale) * w * 3:(y * scale) * w * 3 + w * 3]
            rows.append(b"".join(line[x * scale * 3:x * scale * 3 + 3] for x in range(w2)))
        w, h, data = w2, h2, rows
    else:
        data = [rgb[y * w * 3:(y + 1) * w * 3] for y in range(h)]
    raw = b"".join(b"\x00" + r for r in data)

    def chunk(k, d):
        return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xffffffff)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
                           chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def shot_region(path, gx0, gy0, gx1, gy1):
    """Full-resolution screenshot of a rectangle given in game pixels, for a close look at a few characters."""
    w, h, rgb = grab()
    x0, y0 = at(max(gx0, 0), max(gy0, 0))
    x1, y1 = at(min(gx1, 800), min(gy1, 600))
    rows = [rgb[(y * w + x0) * 3:(y * w + x1) * 3] for y in range(y0, y1)]
    png(path, x1 - x0, y1 - y0, b"".join(rows), 1)
    return path


def shot(path, scale=2):
    w, h, rgb = grab()
    png(path, w, h, rgb, scale)
    return path


# ---------------------------------------------------------------- finding things on screen
def brighten(path, out=None, gain=2.5, box=None, scale=1):
    """A brightened, optionally cropped copy of screenshot `path` (needs Pillow). The crypt is too dark to judge a
    creature's colours from a plain shot. `box` is (x0, y0, x1, y1) in the image's own pixels; returns the new path."""
    from PIL import Image, ImageEnhance
    im = Image.open(path).convert("RGB")
    if box:
        im = im.crop(box)
    if scale != 1:
        im = im.resize((im.width * scale, im.height * scale), Image.LANCZOS)
    im = ImageEnhance.Brightness(im).enhance(gain)
    out = out or str(Path(path).with_name(Path(path).stem + "_bright.png"))
    im.save(out)
    return out


def frame():
    """(left, top, scale) of the game's 800x600 frame on the screen. Windowed (the bot's own mode), it is the window's
    client area; full screen, it is scaled to the screen's height and centred."""
    hwnd = game_window()
    if hwnd and not user32.IsIconic(hwnd):
        r = wt.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(r))
        pt = wt.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        w, h = screen_size()
        if r.right - r.left < w:
            s = (r.bottom - r.top) / 600
            return pt.x + ((r.right - r.left) - 800 * s) / 2, pt.y, s
    w, h = screen_size()
    s = h / 600
    return (w - 800 * s) / 2, 0, s


def at(gx, gy):
    """Screen pixel of game pixel (gx, gy)."""
    x0, y0, s = frame()
    return int(x0 + gx * s), int(y0 + gy * s)


def red(r, g, b):
    """A Revenant's armour: dark, nearly pure red. In a Misc Crypt 4 shot it matched 290 pixels on the Revenant and none
    elsewhere in the view; torchlit brick has too much green."""
    return r > 55 and g < 0.3 * r and b < 0.35 * r


def find_colour(test, gx, gy, radius=120, img=None, fr=None, step=2, min_hits=12):
    """Game pixel (x, y) of the blob of pixels passing `test(r, g, b)` nearest game pixel (gx, gy), within `radius`,
    from a fresh screenshot; None if fewer than `min_hits` match. A save is a second or more old by the time the bot
    clicks, and a wandering creature walks out from under the cursor in that time (ck12, 2026-12-11); a shot is 0.1 s.
    The game shows nothing on hover, so the screen's colours are the only check. `img` and `fr` are for tests."""
    w, h, rgb = img or grab()
    x0, y0, s = fr or frame()
    hits = []
    for y in range(max(0, int(gy - radius)), min(430, int(gy + radius)), step):
        row = int(y0 + y * s) * w * 3
        for x in range(max(0, int(gx - radius)), min(800, int(gx + radius)), step):
            i = row + int(x0 + x * s) * 3
            if test(rgb[i], rgb[i + 1], rgb[i + 2]):
                hits.append((x, y))
    if len(hits) < min_hits:
        return None
    bins = {}
    for x, y in hits:
        bins[(x // 24, y // 24)] = bins.get((x // 24, y // 24), 0) + 1
    top = max(bins.values())
    bx, by = min((k for k, c in bins.items() if c >= top / 3),
                 key=lambda k: (k[0] * 24 + 12 - gx) ** 2 + (k[1] * 24 + 12 - gy) ** 2)
    near = [(x, y) for x, y in hits if abs(x - (bx * 24 + 12)) <= 40 and abs(y - (by * 24 + 12)) <= 50]
    return sum(x for x, _ in near) / len(near), sum(y for _, y in near) / len(near)


def _gold(r, g, b):
    """The menus' gold lettering: bright, green about 0.85 of red, blue well under it. Grey stone and red sky fail."""
    return r > 140 and 0.75 * r < g < 0.95 * r and 0.45 * r < b < 0.78 * r


def gold_bands(x0, x1, y0, y1, img=None, min_count=6, gap=8):
    """Horizontal bands of gold text in a screen rectangle: (top, bottom, left, right, pixels)."""
    w, h, rgb = img or grab()
    out, cur = [], None
    for y in range(y0, y1):
        xs = [x for x in range(x0, x1, 2) if _gold(*rgb[(y * w + x) * 3:(y * w + x) * 3 + 3])]
        if len(xs) >= min_count:
            if cur and y - cur[1] <= gap:
                cur[1] = y
                cur[2] += xs
            else:
                cur = [y, y, list(xs)]
                out.append(cur)
    return [(b[0], b[1], min(b[2]), max(b[2]), len(b[2])) for b in out]


def main_menu(tries=8):
    """main_menu_once, retried: the menu's background is a slideshow that moves the menu, and a read mid-fade fails."""
    for n in range(tries):
        try:
            return main_menu_once()
        except (AssertionError, IndexError):
            if n == tries - 1:
                raise
            wait(1)


def main_menu_once():
    """Screen centres of the main menu's six items, top to bottom. The menu moves with its random background, so it is
    found under the logo and scanned only in the logo's column. The logo is a large gold band, but so can be a warm
    orange sky, so each large band is tried in turn and the first with evenly spaced items under it wins."""
    move(*at(790, 590))                        # the pointer beside the logo stretches its band (16:56 failure)
    wait(0.1)
    img = grab()
    w, h, rgb = img
    left, _ = at(0, 0)
    right, _ = at(800, 0)
    s = frame()[2]
    span = int(86 * s)
    tried = []
    for logo in [b for b in gold_bands(left, right, 0, at(0, 470)[1], img) if b[4] > 300]:   # some slideshows put it low
        xs = sorted(x for y in range(logo[0], logo[1] + 1) for x in range(left, right, 2)
                    if _gold(*rgb[(y * w + x) * 3:(y * w + x) * 3 + 3]))
        cx = xs[len(xs) // 2]                      # the median: a stray gold pixel cannot drag it like the extent
        items = [b for b in gold_bands(cx - span, cx + span, logo[1] + 30, min(logo[1] + int(260 * s), screen_size()[1] - 1), img)
                 if 20 * s / 2.667 <= b[1] - b[0] <= 70 * s / 2.667]
        # a busy background can swallow an item or two, but the items are evenly spaced and Start Game is always found
        # first under the logo, so the six are laid out from the first and the smallest step between found ones
        ys = [(b[0] + b[1]) // 2 for b in items]
        tried.append((logo, len(ys)))
        if len(ys) < 3:
            continue
        step = min(y2 - y1 for y1, y2 in zip(ys, ys[1:]))
        if 60 * s / 2.667 <= step <= 95 * s / 2.667:
            return [(cx, ys[0] + i * step) for i in range(6)]
    raise AssertionError("no logo with a menu under it: %s" % tried)


def load_panel_open():
    """The Load Game panel's gold title, centred at game y 79."""
    x0, _ = at(330, 0)
    x1, _ = at(470, 0)
    _, y0 = at(0, 66)
    _, y1 = at(0, 92)
    return any(b[4] > 150 for b in gold_bands(x0, x1, y0, y1))


def load_save(stem, settle=30):
    """From the main menu, load SaveGames/<stem>.sav. The list is newest first, one row per save."""
    # the game's list takes in saves in subfolders too, so one there shifts every row below it (crypt66, 2026-12-15:
    # a c66_stale folder sent a night of runs to the wrong saves)
    nested = [p for p in (GAME / "SaveGames").rglob("*.sav") if p.parent != GAME / "SaveGames"]
    assert not nested, "saves in a SaveGames subfolder shift the game's list: %s" % nested[:3]
    saves = sorted((GAME / "SaveGames").glob("*.sav"), key=lambda p: -p.stat().st_mtime)
    names = [p.stem.lower() for p in saves]
    assert stem.lower() in names, "no save %r in %s" % (stem, GAME / "SaveGames")
    i = names.index(stem.lower())
    shown = 17                        # rows the list shows; below that, its down arrow scrolls one row a click
    for n in range(6):
        click(*main_menu()[2])
        wait(2.5)
        if load_panel_open():
            break
        step("the Load Game panel did not open (the menu moved?); retrying")
    else:
        raise RuntimeError("could not open the Load Game panel")
    row = i
    if i >= shown:
        for _ in range(i - shown + 1):
            click(*at(500, 450))          # the list's down arrow
            wait(0.25)
        row = shown - 1
    click(*at(205, 168 + 17 * row))   # the list's first row is at game y 168, rows 17 apart
    wait(1)
    click(*at(212, 480))              # Load
    wait(settle)


# ---------------------------------------------------------------- reading a save
SAVES = GAME / "SaveGames"


def entities(stem="QuickSave"):
    """{name: [(x, y, class), ...]} for every top-level part of the live map in a save: the player, companions,
    spawned creatures, generators, markers. Read from the save's `CLayerHolder` stream (savecheck.py explains why every
    `78 9c` is tried)."""
    import savecheck
    raw = (SAVES / (stem + ".sav")).read_bytes()
    live = [t for _, t in savecheck.streams(raw) if t.lstrip().startswith("CLayerHolder")]
    assert live, "no live layer in " + stem
    lines = live[-1].split("\n")
    out = {}
    for i, l in enumerate(lines):
        s = l.strip()
        if not s.startswith("Level Part="):
            continue
        name = px = py = None
        depth = 0
        for j in range(i + 1, min(i + 60000, len(lines))):
            sj = lines[j].strip()
            if sj == "{":
                depth += 1
            elif sj == "}":
                depth -= 1
                if depth == 0:
                    break
            elif depth == 1:
                if sj.startswith("Name=") and name is None:
                    name = sj[5:]
                elif sj.startswith("Position X="):
                    px = float(sj[11:])
                elif sj.startswith("Position Y="):
                    py = float(sj[11:])
        if name and px is not None and py is not None:
            out.setdefault(name, []).append((px, py, s[len("Level Part="):]))
    return out


def player(stem="QuickSave"):
    p = entities(stem).get("Player1")
    assert p, "no Player1 in " + stem
    return p[0][0], p[0][1]


# ---------------------------------------------------------------- map positions on screen
# World coordinates are game screen pixels, 1:1 (LionheartModTools docs/map-editor-design.md: the isometric look is in
# the sprites, not a projection), and the live layer records the camera's top-left as `View Position`. So a map point
# is at game pixel (x - view x, y - view y). An entity's position is at its feet.
def view(stem=None):
    """The camera's top-left in world units, from a save's live layer."""
    import re
    import savecheck
    raw = (SAVES / ((stem or BOT_SAVE) + ".sav")).read_bytes()
    live = [t for _, t in savecheck.streams(raw) if t.lstrip().startswith("CLayerHolder")][-1]
    m = re.search(r"\n\t\tView Position=([-\d.]+),([-\d.]+)\r\n\t\tInt View Position=[^\r\n]*\r\n\t\tPartial File Name=", live)
    assert m, "no layer View Position"
    return float(m.group(1)), float(m.group(2))


def world_to_screen(wx, wy, cam, lift=0):
    """Screen pixel of world point (wx, wy) with the camera's top-left at `cam`; `lift` game pixels up from the feet."""
    return at(wx - cam[0], wy - cam[1] - lift)


def click_entity(name, stem=None, lift=30):
    """Click a named entity, read from the bot's save (save() it first): above its feet, on its body."""
    cam = view(stem)
    x, y, _ = entities(stem or BOT_SAVE)[name][0]
    gx, gy = x - cam[0], y - cam[1] - lift
    assert 0 <= gx <= 800 and 0 <= gy <= 440, "%s is off screen at game pixel %d, %d" % (name, gx, gy)
    step("clicking %s at game pixel %d, %d" % (name, gx, gy))
    click(*at(gx, gy))


def quicksave_key():
    import json
    return json.loads(CAL.read_text(encoding="utf-8")).get("quicksave", "F5") if CAL.exists() else None


BOT_SAVE = "zbot"


def free_name(name):
    """`name`, lowercased, or with v2, v3... added if SaveGames already holds it. Windows writes the file in lower case
    whatever is typed, and load_save matches the stem exactly, so a name is lowercase from the start. Letters and digits
    only: the game drops a typed "-" from the description, so ck12d-hit was saved as ck12dhit and the bot waited for a
    file that never came (2026-12-11)."""
    name = name.lower()
    assert name.isalnum(), "a save name is letters and digits only: %r" % name
    if not (SAVES / (name + ".sav")).exists():
        return name
    n = 2
    while (SAVES / ("%sv%d.sav" % (name, n))).exists():
        n += 1
    return "%sv%d" % (name, n)


# ---------------------------------------------------------------- the save ledger
LEDGER = Path(__file__).resolve().parent / "playbot_saves.json"


def _ledger():
    import json
    return json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.exists() else {}


def _write_ledger(d):
    import json
    LEDGER.write_text(json.dumps(d, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def record_save(name, keep=False, section=None):
    """Note a save the bot made. Called by save(); call it for a save made some other way (a quicksave copied out)."""
    f = SAVES / (name + ".sav")
    d = _ledger()
    old = d.get(name, {})
    d[name] = {"made": time.strftime("%Y-%m-%d %H:%M"), "run": _run_name, "mtime": f.stat().st_mtime if f.exists() else None,
               "keep": keep or old.get("keep", False), "section": section or old.get("section")}
    _write_ledger(d)


def keep_save(name, section=None):
    """Mark a recorded save as a base worth keeping, optionally for a QA section (PY, BC...)."""
    d = _ledger()
    if name not in d:
        f = SAVES / (name + ".sav")
        assert f.exists(), "no such save: %s" % name
        record_save(name)
        d = _ledger()
    d[name]["keep"] = True
    if section:
        d[name]["section"] = section
    _write_ledger(d)


def expire_section(section):
    """A QA section is played out: its bases stop being kept."""
    d = _ledger()
    n = 0
    for v in d.values():
        if v.get("section") == section and v.get("keep"):
            v["keep"] = False
            n += 1
    _write_ledger(d)
    return n


def prune(dry_run=True):
    """Delete every recorded save that is not kept and whose file the bot wrote last. Returns [(name, what)]."""
    d = _ledger()
    out = []
    for name, v in sorted(d.items()):
        if v.get("keep"):
            continue
        f = SAVES / (name + ".sav")
        if not f.exists():
            out.append((name, "gone"))
            if not dry_run:
                del d[name]
            continue
        if v.get("mtime") is None or abs(f.stat().st_mtime - v["mtime"]) > 2:
            out.append((name, "changed since the bot saved it: left alone"))
            continue
        out.append((name, "delete" if dry_run else "deleted"))
        if not dry_run:
            f.unlink()
            del d[name]
    if not dry_run:
        _write_ledger(d)
    return out


def save(name=BOT_SAVE, overwrite=None, keep=False, section=None):
    """Save through the in-game menu as SaveGames/<name>.sav (the file is named after the description), and wait for
    it; returns the name it saved under. Escape, Save Game, clear the description, type the name, Save; the game returns
    to play by itself. No key quicksaves: F2 to F8 do not, and F7 and F9 are not tried.

    Every save is recorded in the ledger. `keep=True` marks it as a base for later runs (with `section`, the QA rows
    it serves); anything else goes at the next prune.

    The bot's scratch save (BOT_SAVE) is replaced each time. Any other name is a checkpoint a later stage or a person
    relies on, so it is never overwritten unless `overwrite=True`: a taken name gets a suffix (free_name) and the log
    says so. The 0.99.61 crypt QA lost a no-truce checkpoint to a second run under the same name."""
    name = name.lower()
    if overwrite is None:
        overwrite = name == BOT_SAVE
    if not overwrite:
        free = free_name(name)
        if free != name:
            log("  %s.sav exists; saving as %s.sav instead" % (name, free))
        name = free
    f = SAVES / (name + ".sav")
    f.unlink(missing_ok=True)       # so no overwrite prompt appears
    key("ESC")
    wait(1.2)
    click(*at(399, 195))            # Save Game in the in-game menu
    wait(1.5)
    for _ in range(30):
        key("BACKSPACE", 0.03)
    for ch in name.upper():
        key(ch, 0.03)
    wait(0.4)
    click(*at(645, 151))            # Save
    end = time.time() + 30
    size = -1
    while time.time() < end:
        wait(0.5)
        if f.exists() and f.stat().st_size == size:
            wait(0.5)
            record_save(name, keep=keep, section=section)
            return name
        size = f.stat().st_size if f.exists() else -1
    raise RuntimeError("the save did not appear")


def quicksave(settle=3):
    """Quicksave and wait until the file is rewritten. QuickSave.sav is the player's own; a run backs it up first."""
    before = (SAVES / "QuickSave.sav").stat().st_mtime if (SAVES / "QuickSave.sav").exists() else 0
    key(quicksave_key())
    end = time.time() + 20
    while time.time() < end:
        wait(0.5)
        if (SAVES / "QuickSave.sav").exists() and (SAVES / "QuickSave.sav").stat().st_mtime > before:
            wait(settle)
            return True
    raise RuntimeError("the quicksave did not happen")


class keep_saves:
    """`with keep_saves():` -- the player's QuickSave.sav and Autosave.sav are put back afterwards, byte for byte and
    with their times, whatever the run did (a map change autosaves)."""

    def __init__(self, names=("QuickSave", "Autosave")):
        self.names = names

    def __enter__(self):
        self.kept = {}
        for n in self.names:
            f = SAVES / (n + ".sav")
            if f.exists():
                self.kept[n] = (f.read_bytes(), f.stat().st_mtime)
        return self

    def __exit__(self, *a):
        import os
        for n, (data, mtime) in self.kept.items():
            f = SAVES / (n + ".sav")
            f.write_bytes(data)
            os.utime(f, (mtime, mtime))
        (SAVES / (BOT_SAVE + ".sav")).unlink(missing_ok=True)
        return False


class keep_quicksave:
    """`with keep_quicksave():` -- the player's QuickSave.sav is put back afterwards, whatever the run did to it."""

    def __enter__(self):
        q = SAVES / "QuickSave.sav"
        self.saved = q.read_bytes() if q.exists() else None
        self.mtime = q.stat().st_mtime if q.exists() else None
        return self

    def __exit__(self, *a):
        import os
        q = SAVES / "QuickSave.sav"
        if self.saved is not None:
            q.write_bytes(self.saved)
            os.utime(q, (self.mtime, self.mtime))
        return False


def find_quicksave_key(candidates=("F5", "F6", "F8", "F2", "F3", "F4")):
    """Press candidate keys in a loaded game until QuickSave.sav changes. F9 and F7 are never tried: one of them may
    be the quick load, which would throw the run's state away."""
    q = SAVES / "QuickSave.sav"
    for k in candidates:
        before = q.stat().st_mtime if q.exists() else 0
        step("trying %s as the quicksave key" % k)
        key(k)
        wait(4)
        if q.exists() and q.stat().st_mtime > before:
            import json
            data = json.loads(CAL.read_text(encoding="utf-8")) if CAL.exists() else {}
            data["quicksave"] = k
            CAL.write_text(json.dumps(data, indent=2), encoding="utf-8")
            return k
        key("ESC")   # close whatever that key opened
        wait(1)
        key("ESC")
        wait(1)
    return None


SCROLL = 440      # world units a second while the cursor rests on a screen edge (measured: 1108 in 2.5 s)


def centre_on_player(tries=4, verify=True):
    """The camera does not follow the player; it moves only by edge scrolling. Save, see where the player is in the
    view, rest the cursor on the edge toward them for as long as the distance needs, and repeat until they are near the
    middle. Leaves BOT_SAVE describing the final view."""
    x0, y0, s = frame()
    w, h = screen_size()
    for _ in range(tries):
        save()
        me, cam = player(BOT_SAVE), view()
        gx, gy = me[0] - cam[0], me[1] - cam[1]
        dx, dy = gx - 400, gy - 220
        if abs(dx) < 120 and abs(dy) < 80:
            return gx, gy
        step("centring: player at game pixel %d, %d" % (gx, gy))
        if abs(dx) >= 120:
            move(int(x0) + 1 if dx < 0 else int(x0 + 800 * s) - 2, int(220 * s))
            wait(abs(dx) / SCROLL)
        if abs(dy) >= 80:
            move(int(x0 + 400 * s), 1 if dy < 0 else h - 2)
            wait(abs(dy) / SCROLL)
        move(int(x0 + 400 * s), int(300 * s))
        wait(0.3)
        if not verify:                # one save a step: trust the scroll, the next step's save checks it
            return 400, 220
    raise RuntimeError("could not centre the camera on the player")


def walk_to(name, on_conversation=None, steps=30, near=120, spawns_at=None, reply_wait=6):
    """Walk the player toward a named entity until it is on screen within `near` game pixels' reach of being
    clicked, re-reading positions from a save every step (the camera does not follow; centre_on_player brings it
    back). If a conversation opens on the way, `on_conversation(replies)` is called to answer it; without one the
    walk stops and returns False. Returns True when the entity is in view. spawns_at: the (x, y) of the generator that
    creates the entity when the player comes near; the walk heads there until the entity exists."""
    for n in range(steps):
        gx, gy = centre_on_player(verify=False)
        ents, cam = entities(BOT_SAVE), view()
        if (gx, gy) == (400, 220):    # the camera was scrolled after that save: it now sits on the player
            me = player(BOT_SAVE)
            cam = (me[0] - 400, me[1] - 220)
        if name in ents:
            tx, ty, _ = ents[name][0]
        elif spawns_at:
            tx, ty = spawns_at
        else:
            raise RuntimeError("%s is not on this map" % name)
        ex, ey = tx - cam[0], ty - cam[1]
        dist = ((ex - gx) ** 2 + (ey - gy) ** 2) ** 0.5
        if name in ents and 40 <= ex <= 760 and 40 <= ey <= 420 and dist <= near * 3:
            return True
        k = min(1.0, 330 / max(dist, 1))
        cx, cy = gx + (ex - gx) * k, gy + (ey - gy) * k
        step("walking toward %s: %d game px away; clicking %d, %d" % (name, dist, cx, cy))
        click(*at(min(max(cx, 20), 780), min(max(cy, 30), 390)))     # clear of the HUD's top edge
        for _ in range(reply_wait):        # a scene can hold the player this long before its conversation opens
            wait(1)
            rs = replies()
            if rs:
                shots = Path(__file__).resolve().parent / "playbot_shots"
                shots.mkdir(exist_ok=True)
                shot(str(shots / (time.strftime("%H%M%S_") + "walk_conversation.png")), 1)
                fx0, fy0, fs = frame()
                step("a conversation opened on the way (%d replies, at game %s)" % (
                    len(rs), [(round((x - fx0) / fs), round((y - fy0) / fs)) for x, y in rs]))
                if not on_conversation:
                    return False
                on_conversation(rs)
                break
    raise RuntimeError("did not reach %s in %d steps" % (name, steps))


# ---------------------------------------------------------------- conversations
def _orange(r, g, b):
    return r > 170 and 70 < g < 170 and b < 90


def _white(r, g, b):
    return r > 175 and g > 175 and b > 175 and max(r, g, b) - min(r, g, b) < 40


def replies(img=None):
    """Screen centres of the open conversation's replies, top to bottom. A reply is white text that starts at the reply
    boxes' indent, game x 444 to 462: the combat log's lines start at the panel's edge (about 413), the speaker's line
    is orange, the icon strip starts further in, and a torch's flame is not white. No such rows, no conversation."""
    if img is None:
        move(*at(200, 40))         # the pointer is white and sits on the reply just clicked: it can join two replies
        time.sleep(0.15)
    w, h, rgb = img or grab()
    x0, _ = at(405, 0)
    x1, _ = at(785, 0)
    _, top = at(0, 90)
    _, y1 = at(0, 598)
    s = frame()[2]
    lo, _ = at(444, 0)
    hi, _ = at(462, 0)
    gap = int(9 * s)          # lines of one reply sit ~4 game px apart, replies ~18
    rows, cur = [], None
    for y in range(top, y1):
        xs = [x for x in range(x0, x1, 2) if _white(*rgb[(y * w + x) * 3:(y * w + x) * 3 + 3])]
        if len(xs) >= 4:
            if cur and y - cur[1] <= gap:
                cur[1] = y
                cur[2] += xs
            else:
                cur = [y, y, list(xs)]
                rows.append(cur)
    rows = [r for r in rows if 3 * s <= r[1] - r[0] <= 60 * s and lo <= min(r[2]) <= hi]

    def boxed(r):
        """A reply sits in a box whose faint left border runs down game x ~446 (mean brightness ~46 against ~10);
        the combat log indents its wrapped lines to the same place, but draws no box."""
        bx0, _ = at(443, 0)
        bx1, _ = at(449, 0)
        ya, yb = max(r[0] - int(2 * s), 0), min(r[1] + int(2 * s), h - 1)
        best = 0
        for x in range(bx0, bx1 + 1):
            col = [max(rgb[(y * w + x) * 3:(y * w + x) * 3 + 3]) for y in range(ya, yb)]
            best = max(best, sum(col) / max(len(col), 1))
        return best >= 28
    def icon_strip(r):
        """The panel's icon strip (hand, bulb, map...) starts near the reply indent too and its frame passes for a box
        border, but its icons sit in bronze-gold frames: 37 gold pixels in its band against none in a reply's."""
        return sum(1 for y in range(r[0], r[1] + 1) for x in range(x0, x1, 2)
                   if _gold(*rgb[(y * w + x) * 3:(y * w + x) * 3 + 3])) >= 12
    rows = [r for r in rows if boxed(r) and not icon_strip(r)]
    return [((min(r[2]) + max(r[2])) // 2, (r[0] + r[1]) // 2) for r in rows]


def choose(n, settle=2):
    """Click the conversation's nth reply (1-based)."""
    rs = replies()
    assert len(rs) >= n, "only %d replies on screen" % len(rs)
    step("choosing reply %d of %d" % (n, len(rs)))
    click(*rs[n - 1])
    wait(settle)


# ---------------------------------------------------------------- the game
def running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Lionheart.exe", "/NH"], capture_output=True, text=True).stdout
    return "Lionheart.exe" in out


def launch(settle=25):
    """Start the game, movies skipped. It runs full screen and minimises whenever it loses focus, which the terminal
    driving the bot takes back between tool calls (dxcfg.ini's display=windowed did not make it a window), so a test
    runs in one process and calls focus() before every step."""
    if running():
        focus()
        return
    subprocess.Popen([str(GAME / "Lionheart.exe"), "/SkipMovies"], cwd=str(GAME))
    t0 = time.time()
    while not game_window() and time.time() - t0 < 30:
        wait(1)
    wait(settle)

def game_window():
    """The game's top-level window handle, or None."""
    pid = None
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Lionheart.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if parts and parts[0].strip('"') == "Lionheart.exe":
            pid = int(parts[1])
    if pid is None:
        return None
    found = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd) or (p.value == pid and user32.IsIconic(hwnd)):
            found.append(hwnd)
        return True
    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found[0] if found else None


def focus(settle=1.5):
    """Bring the game to the front: restore it if minimised, and take the foreground."""
    hwnd = game_window()
    if not hwnd:
        raise RuntimeError("the game is not running")
    # A full-screen game minimises when it loses focus, and a minimised window can still be the foreground one, so
    # being foreground proves nothing: restore it every time it is minimised.
    # Only a minimised game is touched. Taking the foreground for a game that is merely behind leaves it hovering but
    # deaf to clicks (it reads the buttons through DirectInput), and launched and left alone it takes clicks without
    # being the foreground window at all.
    if not user32.IsIconic(hwnd):
        return True
    log("  the game was minimised; restoring it")
    for _ in range(3):
        if not user32.IsIconic(hwnd) and user32.GetForegroundWindow() == hwnd:
            return True
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)   # SW_RESTORE
        # any injected input lets this process take the foreground; F24 does nothing anywhere (an Alt tap, the usual
        # trick, left the game in Windows' menu mode and it swallowed the next click)
        _send(INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0x87, 0, 0, 0, 0))),
              INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0x87, 0, KEYEVENTF_KEYUP, 0, 0))))
        user32.SetForegroundWindow(hwnd)
        time.sleep(settle)
    return not user32.IsIconic(hwnd) and user32.GetForegroundWindow() == hwnd


def quit_game():
    subprocess.run(["taskkill", "/IM", "Lionheart.exe", "/F"], capture_output=True)


if __name__ == "__main__":
    cmd, *a = sys.argv[1:]
    if cmd == "shot":
        print(shot(a[0], int(a[1]) if len(a) > 1 else 2))
    elif cmd == "launch":
        launch(int(a[0]) if a else 25)
        print("running" if running() else "not running")
    elif cmd == "click":
        click(int(a[0]), int(a[1]), a[2] if len(a) > 2 else "left")
    elif cmd == "key":
        key(a[0])
    elif cmd == "quit":
        quit_game()
    elif cmd == "saves":
        sub_cmd = a[0] if a else "list"
        if sub_cmd == "list":
            for name, v in sorted(_ledger().items()):
                there = (SAVES / (name + ".sav")).exists()
                print("%-24s %s  %-5s %-6s %s%s" % (name, v.get("made"), "KEEP" if v.get("keep") else "", v.get("section") or "",
                                                  v.get("run") or "", "" if there else "  (file gone)"))
        elif sub_cmd == "keep":
            keep_save(a[1], a[2] if len(a) > 2 else None)
        elif sub_cmd == "expire":
            print("%d base(s) no longer kept" % expire_section(a[1]))
        elif sub_cmd == "prune":
            for name, what in prune(dry_run="--yes" not in a):
                print("%-24s %s" % (name, what))
        else:
            sys.exit(__doc__)
    else:
        sys.exit(__doc__)
