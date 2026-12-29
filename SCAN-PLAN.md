# Full scan flow: plan (v1, Dec 29, 2026, overnight build)

Goal for the morning: Jason opens the app, presses F8 in the game, hovers items, presses F8 again,
approves a summary, and sees his inventory in the app with details he can edit.

Approved by Jason: build overnight ("create the plan and execute"). Earlier decisions still hold:
PySide6 + SQLite, functions not classes, F8 via GetAsyncKeyState as admin, approve before save.

## Measured geometry (from 3 recordings, windowed and fullscreen, Deco/Use/Equip)
- The inventory window can sit anywhere. Anchor: a vertical frame line of colour (91,123,158),
  279 px tall, whose top is 46 px above and 7 px left of the first slot.
- Slots: 32x32, 36 px apart across, 34 px down, 5 columns x 6 visible rows. Empty slot fill (225,223,213).
- Open tab: the selected tab is red; its left edge is at -2 + 33*index px from the first slot
  (Equip, Use, Set Up, Etc, Cash, Deco), 26 to 12 px above the first slot.

## How a scan works
1. **F8** (game in front) starts a scan. The app finds the inventory window and takes a clean
   "view": the 30 visible slot pictures.
2. **Hover**: when the cursor rests on a slot, the app takes two pictures 0.25 s apart, reads the
   name (tooltip_reader) and ties it to that slot. High beep = read, mid beep = name not readable yet
   (kept for typing later), low beep = rejected (e.g. view out of date).
3. **Scrolling**: after scrolling, the app refreshes the view whenever there is no tooltip and the cursor
   is off the slots (e.g. on the scrollbar). Views are linked by matching rows that stay visible, so
   each slot gets one absolute position. Before a hover counts, the app checks that the slots the
   tooltip doesn't cover still match the current view; if not, low beep: move the cursor off the
   slots once so the view refreshes.
4. **Counting**: slots, not names. Hovering a slot twice counts once. A slot never hovered still counts
   if its picture was linked to a name in an earlier scan ("known by icon").
5. **F8** again ends the scan. A summary window shows: added items, items not seen, names to type
   (pictures the reader couldn't read), and slots it couldn't identify. Nothing is saved until Approve.
6. **Missing items** are only marked removed if Jason ticks "I went through the whole tab" in the
   summary (the handoff rule: only a full scan can remove).

## Data (SQLite, `inventory.db`)
- `items`: one row per physical item: tab, name, icon key, status (owned/removed), first/last seen,
  price paid, date acquired, source, notes.
- `icons`: icon key -> name (+ the 32x32 picture), so later scans need fewer hovers.
- `scans`: when, which tab, full or partial, counts.
- `history`: added / removed / edited events per item.

## App (PySide6)
- Table of items with icon, name, tab, date acquired, price paid, source, notes (editable), search box,
  tab filter, "show removed". Counts by name.
- History tab.
- Status line: scan state, hovers read, beeps.
- Runs as admin (asks itself), like the recorder.

## Files
- `inventory_grid.py`: find window, tab, slots, views, stitching, slot under cursor.
- `scanner.py`: scan session as plain functions over frames (testable by replay) + live capture.
- `inventory_db.py`: SQLite functions.
- `app.py` + `start_app.bat`: the window, F8 polling, summary dialog.
- `test_scan.py`: replays the saved recordings through the scanner and checks the results.

## Assumptions and constraints
- Game at 1920x1080 (windowed or fullscreen); default UI size; inventory not covered by other windows.
- Deco items are always 1 per slot, so the slot picture (with its "1") is a stable icon key.
  Stackable tabs (Use, Etc) would change the picture when the count changes; out of scope for v1.
- Screen pixels only; capture only during a scan with the game in front.
- No live testing overnight: Claude must not capture the game unless Jason started it. Everything is
  tested on the saved recordings; the first live run is Jason's.

## Cost
$0. PySide6 (LGPL), numpy, pillow, mss are free.

## Overnight results (Dec 29-30, 2026)
Built: `inventory_grid.py`, `scanner.py`, `inventory_db.py`, `app.py`, `start_app.bat`,
`test_scan.py`, `test_live.py`. Also: typed names are saved (`glyphs\typed.json`) and the reader
relearns from recordings + typed names (`tooltip_reader.relearn_and_save`).

Everything was tested on saved recordings only (no live capture):

| Test | Result |
|---|---|
| Window found + tab detected, 4 recordings, 3 window positions, windowed + fullscreen | 4 of 4 (Deco, Use, Use, Equip) |
| Replay Deco recording through the scanner | 30 of 30 slots tied to the right name, 0 wrong |
| Replay Use recordings (scrolled / switched tab mid-recording, no clean view after) | hovers after the change refused as "view out of date"; 0 wrong |
| Synthetic scrolling (10-row inventory, 5 scroll positions, then a jump) | all views linked to the right rows; the jump starts a new part |
| Database rules (temp DB) | add 30; rescan adds 0; whole-tab scan with a jacket gone removes 1; partial removes 0; unidentified slot blocks removal; edits + history |
| App, offscreen, temp DB: replayed scan -> summary dialog -> typed name -> approve | 30 items saved, typed name used, grouped view 19 names |
| Simulated live loop (fake F8, cursor, window, clock, screen) | start beep, view, 30 reads, finish, 30 of 30 slots named |
| Reader, fair test across recordings (learn from the others) | 152 of 172 correct, 0 wrong |

Found while building: the selected tab is pink (234,101,129), not red. The game's hand cursor
changes slot pixels, so views are only taken with the cursor off the slots. One recording switched
from Use to Etc mid-scan; the scanner refuses those hovers until a fresh view.

### Known limits (v1)
- Not tried live yet. The first real F8 scan is Jason's.
- After scrolling or switching tabs, the cursor must leave the slots once (e.g. onto the scrollbar);
  until then hovers are refused (low beep).
- If the view after a scroll shares no rows with what was seen, it becomes a separate "part"; then a
  whole-tab scan won't remove anything (it says so).
- Tooltip flipped near the screen's right/bottom edge: not handled (keep the inventory away from them).
- Stack counts (Use/Etc) change slot pictures; v1 is meant for Deco (always 1).
- If the inventory window is moved during a scan, hovers are refused until a fresh view.

## First live use (Dec 29, 14:31)
Jason ran two partial Deco scans in the app: 5 items, then 7 more (12 saved, names correct, nothing
doubled). He also edited a price and cleared it. No errors in app.log. Item-name check added after
that: see NAMES-PLAN.md.

## UI additions (Dec 29, Jason's request)
- Items persist in `inventory.db` between runs (always did). The count line now says so.
- **Delete selected** (or the Delete key): deletes items for good after a Yes/No prompt. Use it for
  mistaken hovers and test data; "Mark sold" keeps a record instead. When no item is left with that
  picture + name, the link is forgotten too, so a wrong name isn't reused by later scans. The History
  tab gets a "deleted" event.
- **Clear all items...**: first a warning with an "also forget learned item pictures" checkbox (off by
  default), then you must type CLEAR. It saves `inventory.backup-<date>-<time>.db` first. Items, scans
  and history are emptied.
- Tested: `test_scan.py` "Delete and clear" (temp DB) and the buttons offscreen with temp files.

## Untradeable items and long names (Dec 29, from Jason's screenshots)
- **Untradeable**: if the slot has the **A** badge (a blue-purple coin instead of the red C coin; it means
  the item can be coloured and then becomes untradeable) **or** the tooltip has the orange "Untradable"
  line, the item is saved as status `untradeable` and kept out of the normal list ("Show removed /
  sold / untradeable" shows it). Equipped items can say Untradable and still have the C badge (Kitty
  Chat Ring), so both signals are used. An owned copy that turns untradeable is switched over, not
  removed and re-added. With identical copies, one without details is switched. Old saves are fixed at
  start-up (`mark_badged_untradeable`).
  - Badge: `inventory_grid.slot_badge`. C has exactly 54 pixels of (222,0,49)/(194,0,31) in the coin
    area; A has 0 red and 39 blue-purple pixels (1 sample: Snow Bear Beanie).
  - "Untradable": exact pixel template `glyphs\untradable.json`, colour (255,170,0), centred on the
    line below the name; tooltip centre = dot left + 108 px.
- **Long names wrap onto 2–3 centred lines with no cyan dot** (Ink-and-Wash Thought Bubble Ring).
  `tooltip_reader.find_title` handles both: dot + one line, or centred lines 15 px apart (at least
  2, centred within 1.5 px, letters starting on the right row). The lines are read and joined with
  spaces. The list check splits the name's words over the lines.
- **Capital I and small l look identical.** The reader read "lnk-and-Wash". If a read isn't listed but
  exactly one I↔l spelling is, that spelling is used.
- Tested on both screenshots, kept in `recordings\screenshot_*.png`. The wrapped title assumes the
  cursor sits where it normally does (not checked live yet). Recorder updated too.

## Dark Seraphim: fixed Dec 29
- Cause (from Jason's two screenshots, `recordings\screenshot_seraphim_*.png`): the item's animated sparkle
  tints part of the name to (247,246,255), below the old white cutoff of 250. Name text is 255 and its shading
  never goes above 219 (172 recorded frames, nothing from 220 to 249), so `WHITE_MIN` is now 230. Letters are
  unchanged and all tests give the same results. The broken typed sample was replaced (backup:
  `glyphs\typed.backup-20261229.json`); learning no longer complains.

## Dark Seraphim: first notes (kept for history)
- Live: hovering Dark Seraphim gives the low beep. Its saved title mask (glyphs\typed.json) has letters with
  pixels missing, so the name is probably animated or glowing: only some pixels reach pure white, and they
  change between the two pictures, so the hover is refused as "tooltip changed". Named correctly anyway
  from the saved picture link. Learning from the typed name failed ("could not work out the letters").
- Added: refused and unreadable hovers during a scan are saved to `recordings\misses\` (cursor crop,
  both pictures, reason in log.jsonl; at most 40 per scan) so the fix can use real pixels.

## Next Session Start Here
0. Dark Seraphim is fixed. Check `recordings\misses\` after scans for any other refused hovers.
0. Live-check a long-name item (wrapped title) and an equipped "Untradable" item in a scan.
0. See NAMES-PLAN.md "Next Session Start Here" first (restart the app for the item list).
1. Jason's morning test (done in part, see above): run `start_app.bat`, approve the admin prompt, open the Deco tab in game,
   F8, hover every item (scroll and flick the cursor onto the scrollbar), F8, tick "Whole Deco tab",
   approve. Then check the list, group by name, edit a price, search.
2. Ask how it went: wrong names? refused hovers? beeps clear? Check `app.log` for errors and the
   "Scan log" tab.
3. Then: a second scan to check nothing is added twice and icons save hovers; Mark sold flow.
