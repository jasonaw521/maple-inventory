# Scan feedback: sounds, slot marks, moved items (v1, Dec 29, 2026)

Jason's asks:
1. Replace the jarring beeps with nicer sounds for scan start and finish.
2. Show a mark at the item when a read completes, drawn over MapleStory.
3. Make sure items that move around (some sold, in-game auto-sort) are never counted twice.

## What happens now (checked in the code)
- **Sounds.** `hover_recorder.beep` calls `winsound.Beep`. That is a raw square tone from the PC
  speaker driver. It also **blocks**: the scan loop pauses for 45–150 ms each time it beeps.
- **Moved items between scans: already safe.** Approving a scan never adds items by position.
  `inventory_db.plan_changes` counts copies of each (name, picture) in the scan and adds only the
  number above what you already own. Hovering 1 of your 2 Dark Seraphims, wherever it sits now,
  adds nothing. Removals only happen after a whole-tab scan, by the same count.
- **Moved items during a scan: a real gap.** Within one scan, slots are tied to their positions.
  If you sort or move items mid-scan, the new layout doesn't line up as a scroll. It is kept as a
  second "part", and the slots of both parts are counted. So a moved item could be counted twice.
  Removal is already blocked in that case ("views couldn't all be linked"), but additions aren't.

## Plan
### 1. Sounds (sounds.py, new)
- Make short, soft sounds with numpy when the app starts: sine tones with smooth fade-in and
  fade-out and a little shimmer. Save them as WAV files in a `sounds\` cache folder.
- Play them with `winsound.PlaySound(..., SND_ASYNC)`. The sound plays in the background, so
  scanning no longer pauses.
- The sounds:
  - Scan start: a rising two-note chime.
  - Item read: a soft, short "tick/pop", quieter than the start and finish chimes.
  - Name not read (you type it later): a gentle low double tap.
  - Rejected hover (empty slot, view out of date): silent by default.
  - Scan finished: a falling three-note chime that resolves.
  - Error (no inventory found): one soft low tone.
- Settings: the "Sounds" checkbox replaces "Beeps", plus a volume slider. If you drop your own
  `.wav` files into `sounds\` with the same names, the app plays yours instead.

### 2. Mark on the slot (marker.py, new)
- A small see-through window draws a ring around the slot that was just read, for about 0.6 s:
  - green ✓ when the name was read
  - amber when it wasn't read
  - orange when the item is untradeable
- It goes around the **slot**, not the cursor. We know exactly where the slot is from the grid
  position (`inventory_grid.slot_box`), and the window's spot on screen.
- It is set up like the overlay: always on top, never takes focus, and left out of screen
  captures, so the reader never sees it. It is also **click-through** (WS_EX_TRANSPARENT +
  WS_EX_LAYERED), so the game still gets every mouse move and click, and hovering isn't affected.
- If the grid moves, the next view picks up the new spot. A ring is only drawn for a hover that
  was just checked against the current grid position, so it can't land in the wrong place.
- Optional extra, worth having: keep a small dot on **every slot read this scan** until the scan
  ends, so you can see what's left. When you scroll, the dots move with the rows, because the scan
  already tracks the scroll offset. Can be turned off in settings.

### 3. Moved items during a scan
- When a new view of the same tab, at the same window position, contains the **same pictures in a
  different order** and doesn't line up as a scroll, treat it as "rearranged":
  - Drop that tab's old layout and start a fresh one.
  - Keep every name already read. `finish` already names a slot from any hover with the same
    picture, so moved items don't need hovering again.
  - Clear the slot dots and show "Items moved: layout restarted, names kept" on the overlay.
- The same pictures with a few missing (you sold some) counts as rearranged too.
- A test replays a recorded scan with the views shuffled partway through, and checks the counts
  stay correct.

## What can't be told apart (honest limits)
- Two copies of the same item look identical in pixels. If you sell one and buy another of the
  same item, the count is unchanged and the ledger stays correct. But the price paid and notes stay
  with whichever copy was recorded first.
- A partial scan (not the whole tab) can't notice sold items. Only a whole-tab scan removes them.
- **Exclusive** fullscreen can hide any on-top window, including the overlay. Borderless or
  windowed fullscreen is fine. Worth checking on your 1920x1080 setup.

## Assumptions and constraints
- Screen pixels only. No game memory, files, keys or clicks (unchanged rules).
- Windows 11, Python 3.14, PySide6. Only stdlib (`winsound`) and numpy are used for sound, so no
  new packages and no sound files downloaded from the web.
- Checks run on temp copies and never touch the real app.log, inventory.db or typed.json.

## Cost
- $0. Everything is free tools already installed.

## Built Dec 29 (Jason approved parts 1–3 plus the dot extra)
- **sounds.py:** six chimes, made once per volume as WAV files in %TEMP%\maple-inventory-sounds.
  Python can't play from memory in the background, so they're played from those files.
  - Peaks are 0.28–0.42 of full scale at volume 100.
  - Each sound fades to 0 at the end, so there's no click.
  - A "Play sounds" button previews them.
- **scanner.py:**
  - `play()` replaces `chirp()`. Refused hovers are now silent.
  - `looks_rearranged`, `fits_somewhere`, `restart_tab`, and `session["kept"]` (names, unread title
    lines and untradeable counts carried across a restart).
  - `view_marks` / `screen_marks`; tick emits ("marks", …) and ("moved", text).
  - Hover info has the slot's `box` on screen.
- **marker.py:** a click-through, no-focus window that is left out of screen captures. It shows
  a fading ring on the slot just read, plus dots (grey ring = same picture as a read slot).
- **inventory_db.plan_changes:** a tab marked "moved" never removes items, and the summary says why.
- **app.py settings:**
  - "Flash a ring on each slot read" and "Keep a dot on read slots".
  - "Sounds" replaces the "Beeps" label.
  - Volume slider (saved as `volume`).
- **Test results:**
  - test_scan has a new "Items moved during a scan" group (11 checks): sorted, then 2 sold and
    sorted again, approve adds 0 and removes 0, and a plain scroll isn't a move.
  - The scroll "jump" test now uses pictures that really are new (another tab's), because
    reversed rows of seen pictures are a move.
  - Results: WRONG 0, problems 0; test_names ALL OK.
  - The offscreen check (marks drawn over the real Deco grid, settings wiring, temp files only)
    passed.

## Next Session Start Here
1. **Real-desktop marker check** (click-through, no focus, 0% in capture). It needs the game
   **not** in front, and it refused to run on Dec 29 because the game was in front. Script:
   scratchpad `marker_desktop_check.py`. If the scratchpad is gone, rebuild it from this
   description.
2. **Live test by Jason:**
   - Do the chimes sound good, and is the volume right?
   - Do the ring and dots line up on the slots in fullscreen 1920x1080?
   - Does hovering still work with the marks on top?
   - Sort mid-scan: does it say "Items moved" and give the right counts?
3. If the ring or dots don't show in fullscreen, the game is probably in exclusive fullscreen.
   Try borderless or windowed.
