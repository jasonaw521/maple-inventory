# UI refresh: plan (v1, Dec 29, 2026)

Jason's request: sleeker, modern look, plus a small overlay in front of MapleStory that shows each item
as it is read (icon + name) instead of relying on beeps alone.

Jason's choices (Dec 29):
- Overlay content: **last item + count**.
- **Both** the overlay and the main window get a dark theme.

## Overlay
```
+-------------------------------+
| ● SCANNING · Deco     12 read |
|-------------------------------|
| [icon] Dark Seraphim        ✓ |
|        UNTRADABLE             |
|-------------------------------|
| Snow Earrings · Santa Beard · |
+-------------------------------+
```
- Small frameless dark card with rounded corners, always on top, **never takes focus**.
  - The scan pauses whenever the game isn't the front window, so stealing focus would break it.
    The overlay uses Qt `WindowDoesNotAcceptFocus` / `WA_ShowWithoutActivating` plus Win32
    `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`.
- **Excluded from screen capture** with `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` (Windows 10
  2004+). Otherwise the app's own captures would include the overlay sitting on the game. Checked on
  Jason's PC with a test capture of the overlay's own area (not the game).
  - If exclusion isn't available, the overlay hides itself for the instant of each capture instead.
- Shows: scan state (idle / scanning / finished), tab, number read. The card shows the last hover:
  - **Read**: slot icon, name, ✓/? (item list), orange UNTRADABLE tag.
  - **Unread**: icon and "name not readable yet: type it at the end".
  - **Refused**: the reason in red (e.g. "move the cursor off the slots once").
  - A line under it lists the previous few names.
- Appears when a scan starts, stays during the scan, shows "Finished: approve in the app" for a few
  seconds, then hides. A main-window option keeps it always visible.
- Drag it by its title row (Qt `startSystemMove`, no subclass). Its position is remembered in
  `settings.json`. Default position: near the top-left of the game window.
- Beeps stay (you can turn them off in settings).

## Main window (dark theme)
- A single Qt style sheet: dark background, rounded buttons and fields, one accent colour, Segoe UI.
- Header row of stat "chips": owned, untradeable, not in list (?), total paid.
- Item table: taller rows with bigger icons, alternating row shades, ✓ in green and ? in amber,
  UNTRADABLE tag. Same columns and editing as now.
- The scan summary dialog and the message boxes get the same style.
- Same features and the same functions; only the look changes, plus the overlay and the settings
  for it.

## Files
- `overlay.py` (new, functions only): build_overlay, show_hover, show_state, hide, Win32 helpers
  (no-activate style, capture exclusion), position save/load.
- `theme.py` (new): the style sheet and colours.
- `app.py`: applies the theme, builds the overlay, sends it scan events, adds stat chips and options.
- `scanner.py`: hover events carry the slot picture, name, untradable flag and tab.
- `settings.json` (created at runtime): overlay position, always-show, beeps on/off.

## Assumptions and constraints
- The game runs fullscreen but stays capturable, so it's likely borderless. A topmost window shows over it.
  An overlay from another tool is already visible over his game. If true exclusive fullscreen ever hides the
  overlay, the beeps still work.
- Screen-pixel rules unchanged. The overlay only displays; it never sends input to the game.
- Functions only: Qt widgets used as they are, no subclasses.

## Cost
$0 (PySide6, ctypes).

## Built (Dec 29)
- `theme.py` (dark style sheet, colours), `overlay.py` (card, Win32 no-activate + capture exclusion,
  settings.json), `app.py` (theme, stat chips, styled table, overlay events, "Scan & settings" tab
  with overlay/beep options), `scanner.py` (hover events carry name/picture/tab/untradable; beeps
  can be turned off).
- Checks:
  - All tests pass (scan replay, live-loop simulation, names).
  - Offscreen renders of the main window and the overlay (read / untradable / refused).
  - On the real desktop: the overlay does **not** take focus, **is excluded from screen capture**
    (0% of its pixels in an mss grab of its area), and closing the main window still quits the app.
- Not yet tried over the game in fullscreen.

## Next Session Start Here
1. Jason: live test with the overlay. Does it stay on top in fullscreen, without stealing focus? Does a
   scan still run while it's showing? Is it readable?
2. Tweak size, position and colours to taste.
