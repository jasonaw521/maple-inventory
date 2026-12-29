# Handoff: MapleStory Classic inventory manager

Written Dec 29, 2026, from a Claude chat. Owner: Jason.
Project folder: `C:\Users\jason\claude-home\maple-inventory`

## Goal
A Windows desktop app that imports Jason's in-game NX (Deco tab) inventory and lets him
view and manage it outside the game, with the feel of a crypto portfolio manager.
A later version compares the imported items with market prices and trends to help time sales.

## Decided by Jason
- PC-native app, not a phone app.
- Start small: NX items only.
- Target 1920x1080.
- Build our own import; MeowDB's seems unreliable to him.
- Import by hovering: one hotkey starts a scan, he hovers each item in game, and the
  tooltip confirms each item by name. Not a screenshot-only import.
- No market data for now. He keeps using maplestory.watch (ms.watch) for tracking and price checks.
- Later: compare to market prices and trends, only for items already imported.

- Python + PySide6, data in a local SQLite file. (Confirmed Dec 29, 2026.)
- Plain standalone functions over classes where practical. (Confirmed Dec 29, 2026.)
- Finish a scan with the same hotkey, then approve a summary of changes before anything saves. (Confirmed Dec 29, 2026.)
- Jason plays **fullscreen 1920x1080 on the primary monitor**; captures work there (not blank) and match
  windowed frames. For testing he also runs it windowed (1920x1080 picture area) on the 2560x1440
  monitor left of the primary. UI Size setting: Ideal.
- Hotkey F8 is free in his key setup, **but MapleStory blocks it**: with the game in front, neither
  RegisterHotKey nor GetAsyncKeyState sees F8 (tested Dec 29, 2026 with `key_test.py`). He also had to
  work around keys the game swallows for a Wootility macro. So the recorder now starts and stops with
  Enter in its console (`--key F8` keeps the old mode). **This affects the decided "one hotkey starts a
  scan" design: the app needs a different trigger. Ask Jason before choosing one.**
  Update: running as **administrator**, F8 is seen via GetAsyncKeyState (not RegisterHotKey) with the
  game in front. Using admin for the app is pending Jason's OK (see READER-PLAN.md).
- First real recording: `recordings\20261229_042713` (33 hovers). Findings and the reader plan are in
  `READER-PLAN.md`.

## Version 1 scope
1. **Hover import**: hotkey, hover, approve changes.
2. **Inventory view**: icon grid or table, search, filters, quantities.
3. **Item details**: price paid, date acquired, source (crate, bought, traded), notes.
4. **History**: added, sold, stamped or moved between scans.

Keep dated scans and price paid from day one, so profit and trends can be added later.
Out of scope: EXP and loot tracking, in-game price card, stat-roll equips, any game automation.

## Import design
- Take one clean frame of the grid first, and find the occupied slots.
- Accept a name only when two readings in a row agree. Reject unclear readings; never guess.
- Count slots, not names: three identical items in three slots are three items, and
  hovering one slot twice counts once.
- Track scrolling by matching the rows that stay visible.
- Treat an item as missing only if the whole tab was covered. A partial scan only adds or updates.
- Link each icon to its confirmed name, so later scans need hovers only for new or uncertain items.
- Some NX items share a name, so check name and icon together. Lookalikes are common, so compare color too.

## Reader notes
- Match the game's pixel font with glyph templates. General OCR does badly on it: one
  open-source tracker got about 40% of stack counts right with OCR straight off the screen.
- At 1920x1080 the game may stretch a 1366x768 picture and blur text. Check this on real frames first.
- maplestory.io icons reportedly don't match Classic's art, so learn icons from Jason's own captures.
- References:
  - https://github.com/Kwuasimoto/classic-exp-tracker : glyph matching, code is MIT.
  - https://github.com/lVlrChris/msc-price-tracker : reads inventory grids. License not checked; don't copy code.

## Safety rules
- Screen pixels only. Do not open the game's process, read its memory or files, hook or inject,
  or send it keys or clicks.
- Capture only during a scan, and only while the game is the front window.
- Nexon has not clearly approved screen-reading tools, so some ban risk remains. A fan site reports
  about 8 one-day bans in Mapleland (Korea) for a tracker that read the screen every second.

## Market sites, for later (checked Dec 29, 2026; re-check before use)
| Site | Status |
|---|---|
| maplestory.watch | Off limits. Terms ban scripts, apps and AI assistants (Claude is named) from reading it. Don't fetch it. |
| meso.watch (MesoWatch) | No scraping or bulk copying without permission. |
| MeowDB / NiaDB | API calls need emailed permission first. |
| mesos.watch | Official API on paid plans. Merchant: 1,000 market calls a day, 60 items per price call, up to 90 days of an item's sales. Price of the plan and NX coverage not checked. |
| maplestory.market | Free key after admin approval, 6 calls an hour. Requires a visible credit, checked on a public page; ask how that works for a private desktop app. |

meso.watch and mesos.watch are different sites.

## Current state
| File | What it is |
|---|---|
| `hover_recorder.py` | Records sample hovers: `grid.png`, two crops per hover, `log.json`, then a zip in `recordings\` |
| `start_recorder.bat` | Installs `mss` and `pillow`, then starts the recorder |

- Dec 29, 2026: ran on Windows 11, Python 3.14.10, mss 10.2.0, pillow 13.0.0. Hotkey, window
  lookup (title `MapleStory`, class `MapleStoryClass`), capture on the negative-coordinate second
  monitor, saving and zipping all work. Only fix needed: `mss.mss()` -> `mss.MSS` (deprecated in mss 10).
- A smoke test accidentally captured one frame of the game outside a scan (kept at Jason's request,
  as `recordings\smoke_042021`). Future tests must check the front window first.
- Tooltip reader built Dec 29, 2026 (`tooltip_reader.py`, `test_reader.py`, `glyphs\`): 0 wrong names,
  29/31 on a fair holdout. Details, results and next steps: `READER-PLAN.md`.
- Recorder now starts/stops with F8 (GetAsyncKeyState) and asks for admin; `--console` without admin.
- Dec 30, 2026 (overnight): full scan flow built and tested on recordings: `app.py` (PySide6),
  `scanner.py`, `inventory_grid.py`, `inventory_db.py` (SQLite `inventory.db`), `start_app.bat`.
  First live scans worked Dec 29 (12 Deco items saved). Plan, test results, limits: `SCAN-PLAN.md`.
- Item-name check (Dec 29): names are checked against the OSMS Data Explorer list (CC BY 4.0,
  credit shown in the app). ✓ = listed, ? = not listed, still saved, re-checked on each list update.
  The list also breaks ties and suggests names with unlearned letters. Details: `NAMES-PLAN.md`.

## Next steps
1. Run `start_recorder.bat` (or `py -m pip install mss pillow`, then `py hover_recorder.py`) and fix any Windows problems.
2. Jason records 10-15 hovers: game windowed or borderless, Deco tab open, F8 to start, F8 to stop.
   Include lookalikes and stacked items.
3. Look at the frames: check scaling, tooltip layout, slot grid and quantity digits.
4. Build the tooltip reader and report how many of the recorded items it reads correctly.
5. Then icon matching and the full scan, then the database and inventory view.

## Open questions for Jason
- None right now (UI Size = Ideal, windowed and F8 answered above).
