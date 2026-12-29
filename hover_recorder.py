"""
Hover recorder for the MapleStory inventory manager (Windows).

Saves sample pictures of item tooltips so the inventory reader can be built and
tested on real frames from your screen.

What it does
  - In the game, press F8 to start, hover items, press F8 again to stop.
  - Only records while the game window is in front.
  - Reads the screen and whether F8 is held down. It never opens the game's
    process, reads its memory, sends keys or clicks, or uploads anything.

Why admin: MapleStory hides key presses from normal programs while it is in
front. Run as administrator, this script can see F8 (GetAsyncKeyState; the
RegisterHotKey route stays blocked). It asks for admin itself.

Setup:  py -m pip install mss pillow
Run:    py hover_recorder.py              (F8, asks for admin)
        py hover_recorder.py --key F10    (another F key)
        py hover_recorder.py --console    (no admin: start and stop with Enter
                                           in this console instead)
"""

import argparse
import ctypes
import json
import sys
import time
import zipfile
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

# ---------- Settings ----------
POLLS_PER_SECOND = 20
REST_SECONDS = 0.25        # cursor must be still this long to count as a hover
SECOND_LOOK_SECONDS = 0.25  # then one more picture, to check readings agree
TOOLTIP_WAIT_SECONDS = 0.75  # keep looking this long for a tooltip before giving up
STILL_PIXELS = 3           # wobble allowed while "still"
CROP_SIZE = (1000, 900)    # area saved around the cursor
MAX_SECONDS = 120
MAX_HOVERS = 40
FOCUS_WAIT_SECONDS = 10    # console start: time to click into the game
SETTLE_SECONDS = 1.0       # then this long to move the cursor off the inventory
BROWSER_CLASSES = ("chrome_", "mozilla", "applicationframe")

VK_F1 = 0x70
ELEVATED_FLAG = "--elevated"   # internal: marks the admin copy of this script


# ---------- Pure helpers (no Windows calls) ----------
def is_game_window(title, class_name):
    """True for the game, False for browser tabs that mention MapleStory."""
    if class_name.lower().startswith(BROWSER_CLASSES):
        return False
    return "maplestory" in title.lower()


def crop_box(cursor, window_size, crop_size=CROP_SIZE):
    """Box (left, top, right, bottom) around the cursor, kept inside the window."""
    box = []
    for position, full, wanted in zip(cursor, window_size, crop_size):
        size = min(wanted, full)
        start = min(max(position - size // 2, 0), full - size)
        box.append((start, start + size))
    (left, right), (top, bottom) = box
    return left, top, right, bottom


def new_hover_state():
    return {"anchor": None, "since": 0.0, "shots": 0}


def shots_due(state, cursor, now):
    """Update the hover state. Returns 1 or 2 when that picture is due, else 0."""
    anchor = state["anchor"]
    moved = anchor is None or max(
        abs(cursor[0] - anchor[0]), abs(cursor[1] - anchor[1])
    ) > STILL_PIXELS
    if moved:
        state.update(anchor=cursor, since=now, shots=0)
        return 0
    rested = now - state["since"]
    if state["shots"] == 0 and rested >= REST_SECONDS:
        state["shots"] = 1
        return 1
    if state["shots"] == 1 and rested >= REST_SECONDS + SECOND_LOOK_SECONDS:
        state["shots"] = 2
        return 2
    return 0


def tooltip_signature(image, cursor):
    """Fingerprint of the item tooltip at the cursor, or None if there isn't one.

    Uses the item title found by tooltip_reader.find_title (one line next to the
    cyan dot, or a wrapped centred title with no dot) plus the Untradable flag,
    so two pictures of the same tooltip match and a changed item does not."""
    import numpy as np
    from tooltip_reader import find_title
    title = find_title(np.asarray(image), cursor)
    if title is None:
        return None
    return (title["dot"], title["untradable"],
            tuple((band.shape, band.tobytes()) for band in title["lines"]))


def looks_blank(image):
    """Exclusive fullscreen usually captures as one flat color."""
    return all(high - low < 8 for low, high in image.convert("RGB").getextrema())


# ---------- Windows calls ----------
def load_user32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    return user32


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def relaunch_as_admin(arguments):
    """Start an admin copy of this script in a new window (Windows asks first).
    True if it started."""
    params = " ".join([f'"{Path(__file__).resolve()}"', *arguments, ELEVATED_FLAG])
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, params, str(Path(__file__).resolve().parent), 1)
    return result > 32


def use_real_pixels(user32):
    """Without this, Windows display scaling gives wrong coordinates."""
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except AttributeError:
        pass
    user32.SetProcessDPIAware()


def front_window(user32):
    """Details of the window in front, with its picture area in screen pixels."""
    handle = user32.GetForegroundWindow()
    if not handle:
        return None
    title = ctypes.create_unicode_buffer(256)
    class_name = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(handle, title, 256)
    user32.GetClassNameW(handle, class_name, 256)
    rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
    user32.GetClientRect(handle, ctypes.byref(rect))
    user32.ClientToScreen(handle, ctypes.byref(origin))
    return {
        "handle": handle, "title": title.value, "class": class_name.value,
        "left": origin.x, "top": origin.y,
        "width": rect.right, "height": rect.bottom,
    }


def cursor_position(user32):
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def new_key_state(virtual_key):
    return {"key": virtual_key, "down": False}


def key_pressed(user32, state):
    """True once each time the key goes down. Only reads the key's state."""
    value = user32.GetAsyncKeyState(state["key"])
    down = bool(value & 0x8000)
    pressed = (down and not state["down"]) or (not down and value & 1)
    state["down"] = down
    return bool(pressed)


def enter_pressed():
    """True if Enter was pressed in this console since the last check."""
    import msvcrt
    pressed = False
    while msvcrt.kbhit():
        if msvcrt.getwch() in "\r\n":
            pressed = True
    return pressed


def wait_for_game(user32, seconds=FOCUS_WAIT_SECONDS):
    """The game window once it is in front, or None after the time runs out."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        window = front_window(user32)
        if window and is_game_window(window["title"], window["class"]):
            return window
        time.sleep(1 / POLLS_PER_SECOND)
    return None


def beep(pitch, milliseconds=45):
    import winsound
    winsound.Beep(pitch, milliseconds)


# ---------- Recording ----------
def grab(screen, window, box=None):
    """Picture of the game window, or of a box inside it."""
    from PIL import Image
    left, top, right, bottom = box or (0, 0, window["width"], window["height"])
    shot = screen.grab({
        "left": window["left"] + left, "top": window["top"] + top,
        "width": right - left, "height": bottom - top,
    })
    return Image.frombytes("RGB", shot.size, shot.rgb)


def record(user32, screen, window, folder, stop_pressed, stop_hint):
    """Record hovers until stop_pressed() is True, the time limit or the hover limit."""
    folder.mkdir(parents=True)
    first = grab(screen, window)
    if looks_blank(first):
        folder.rmdir()
        print("The capture came out blank. Switch the game to windowed or "
              "borderless, then try again.")
        return None
    first.save(folder / "grid.png")
    beep(900)
    print(f"Recording. Rest on each item until the high beep. {stop_hint}")

    log = {"window": {k: window[k] for k in ("title", "class", "width", "height")},
           "hovers": []}
    state, hovers, started = new_hover_state(), 0, time.monotonic()
    while time.monotonic() - started < MAX_SECONDS:
        time.sleep(1 / POLLS_PER_SECOND)
        if stop_pressed():
            break
        current = front_window(user32)
        if not current or current["handle"] != window["handle"]:
            state = new_hover_state()   # paused: something else is in front
            continue
        window = current                # follows the game if it is moved
        x, y = cursor_position(user32)
        cursor = x - window["left"], y - window["top"]
        if not (0 <= cursor[0] < window["width"] and 0 <= cursor[1] < window["height"]):
            state = new_hover_state()
            continue
        now = time.monotonic()
        shot = shots_due(state, cursor, now)
        if not shot:
            continue
        box = crop_box(cursor, (window["width"], window["height"]))
        image = grab(screen, window, box)
        signature = tooltip_signature(image, (cursor[0] - box[0], cursor[1] - box[1]))
        if shot == 1:
            if signature is None:
                # No tooltip (empty space, scrollbar...). Keep looking for a moment
                # in case it appears late, then give up without a sound.
                late = now - state["since"] > REST_SECONDS + TOOLTIP_WAIT_SECONDS
                state["shots"] = 2 if late else 0
                continue
            state["first"] = (image, signature, box, cursor)
            state["since"] = now - REST_SECONDS   # second look comes a fixed time later
            continue
        first_image, first_signature, first_box, first_cursor = state.pop("first")
        if signature != first_signature:
            continue                  # tooltip changed (scrolling?): drop it silently
        hovers += 1
        for letter, picture, picture_box, picture_cursor in (
                ("a", first_image, first_box, first_cursor), ("b", image, box, cursor)):
            name = f"hover_{hovers:02d}_{letter}.png"
            picture.save(folder / name)
            log["hovers"].append({"file": name, "cursor": picture_cursor, "crop": picture_box})
        beep(1300)
        print(f"  {hovers} recorded")
        if hovers >= MAX_HOVERS:
            break

    (folder / "log.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    beep(600)
    print(f"Stopped with {hovers} hovers.")
    return folder


def make_zip(folder):
    target = folder.with_suffix(".zip")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        for path in sorted(folder.iterdir()):
            archive.write(path, path.name)
    return target


def parse_key(text):
    number = text.upper().removeprefix("F")
    if not number.isdigit() or not 1 <= int(number) <= 11:
        raise argparse.ArgumentTypeError("use F1 to F11")  # Windows reserves F12
    return int(number)


def new_folder():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path(__file__).resolve().parent / "recordings" / stamp


def run_console_mode(user32, screen):
    """Start with Enter here, click into the game, stop with Enter here."""
    stop_hint = "To stop, Alt+Tab back to this window and press Enter."
    while True:
        input("\nReady. In the game, open the Deco tab. Then press Enter here "
              "(Ctrl+C to quit).")
        print(f"Click the game's title bar within {FOCUS_WAIT_SECONDS} seconds...")
        window = wait_for_game(user32)
        if not window:
            print("The game didn't come to the front in time.")
            continue
        print("Game found. Move the cursor off the inventory.")
        time.sleep(SETTLE_SECONDS)
        window = front_window(user32)
        if not window or not is_game_window(window["title"], window["class"]):
            print("The game lost focus before the start. Try again.")
            continue
        enter_pressed()  # drop any Enter typed before the start
        folder = record(user32, screen, window, new_folder(), enter_pressed, stop_hint)
        if folder:
            print(f"Saved: {make_zip(folder)}")


def run_key_mode(user32, screen, key):
    """Start and stop with an F key, pressed while the game is in front.
    Needs admin: the game hides key presses from normal programs."""
    state = new_key_state(VK_F1 + key - 1)
    stop_hint = f"Press F{key} again to stop."
    print(f"Ready. In the game, open the Deco tab, move the cursor off the "
          f"inventory and press F{key}. Press Ctrl+C here to quit.")
    while True:
        time.sleep(1 / POLLS_PER_SECOND)
        if not key_pressed(user32, state):
            continue
        window = front_window(user32)
        if not window or not is_game_window(window["title"], window["class"]):
            print(f"F{key} seen, but the game isn't in front. Click into the game first.")
            continue
        folder = record(user32, screen, window, new_folder(),
                        lambda: key_pressed(user32, state), stop_hint)
        if folder:
            print(f"Saved: {make_zip(folder)}")


def main():
    parser = argparse.ArgumentParser(description="Record item hovers in MapleStory.")
    parser.add_argument("--key", type=parse_key, default=8, help="F1 to F11 (default F8)")
    parser.add_argument("--console", action="store_true",
                        help="no admin: start and stop with Enter in this console")
    parser.add_argument(ELEVATED_FLAG, action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != "win32":
        sys.exit("This only runs on Windows.")
    try:
        import mss
        import PIL  # noqa: F401
    except ImportError:
        sys.exit("Run this first:  py -m pip install mss pillow")

    console = args.console
    if not console and not is_admin():
        if relaunch_as_admin([f"--key F{args.key}"]):
            print("Opened the recorder in a new admin window. Use that one; "
                  "you can close this one.")
            return
        print("Admin was declined, so the game would hide F-key presses. "
              "Using Enter in this console instead.")
        console = True

    user32 = load_user32()
    use_real_pixels(user32)
    try:
        open_screen = getattr(mss, "MSS", None) or mss.mss  # mss 10 renamed it
        with open_screen() as screen:
            if console:
                run_console_mode(user32, screen)
            else:
                run_key_mode(user32, screen, args.key)
    except (KeyboardInterrupt, EOFError):
        print("Closed.")
    finally:
        if args.elevated:   # the admin window closes on exit; let the user read it
            try:
                input("Press Enter to close this window.")
            except (KeyboardInterrupt, EOFError):
                pass


if __name__ == "__main__":
    main()
