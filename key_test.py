"""
Key test: which ways of noticing F8 still work while MapleStory is in front?

Checks two methods side by side and prints each time one notices a press:
  hotkey  - RegisterHotKey (what hover_recorder.py uses now)
  async   - GetAsyncKeyState (only reads whether the key is down)

Takes no pictures and sends nothing to the game. Ctrl+C to quit.
Run: py key_test.py
"""

import ctypes
import time
from ctypes import wintypes

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
VK_F8 = 0x77


def front_title(user32):
    title = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(user32.GetForegroundWindow(), title, 256)
    return title.value


def main():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetAsyncKeyState.restype = ctypes.c_short
    registered = user32.RegisterHotKey(None, 1, MOD_NOREPEAT, VK_F8)
    print(f"hotkey registered: {bool(registered)}")
    print("Press F8 a few times with the game in front, then a few times with "
          "this window in front. Ctrl+C to quit.\n")
    message, was_down = wintypes.MSG(), False
    try:
        while True:
            time.sleep(0.01)
            while user32.PeekMessageW(ctypes.byref(message), None, WM_HOTKEY, WM_HOTKEY, 1):
                print(f"{time.strftime('%H:%M:%S')}  hotkey  front: {front_title(user32)}")
            down = bool(user32.GetAsyncKeyState(VK_F8) & 0x8000)
            if down and not was_down:
                print(f"{time.strftime('%H:%M:%S')}  async   front: {front_title(user32)}")
            was_down = down
    except KeyboardInterrupt:
        pass
    finally:
        user32.UnregisterHotKey(None, 1)


if __name__ == "__main__":
    main()
