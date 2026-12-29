# Item-name check: plan (v1, Dec 29, 2026)

Goal: check every name the reader reads, or that Jason types, against a list of real MapleStory
Classic World item names. Must still work on the first hour of a new patch, when new NX items
are not in any list yet.

Status: **built Dec 29.** Jason approved the ✓/? check plus options A and B. Option C is not built.
Tested offline (results below). Not yet used in a live scan.

## Source chosen: OSMS Data Explorer public dataset
- URL: `https://osmsdataexplorer.com/data/api/v1/` (repo: github.com/ohmi69/osms_datamine_dashboard).
- Extracted from the Classic World game client. 3,147 Cash Shop records (2,784 equipment
  cosmetics) and 2,451 regular items (Equip, Use, Etc, Set Up), with item IDs and gender.
- **Licence: CC BY 4.0, published for reuse ("use it for anything... as long as you credit it").**
  Required credit, to show in the app:
  `Data from OSMS Data Explorer (https://osmsdataexplorer.com), CC BY 4.0`.
  Names are (c) Nexon and not covered by the licence; personal use only, nothing redistributed.
- Update check is cheap: `meta.json` (1.7 KB) gives a sha256 per file. Download a file again only when
  its hash changes. Data last changed Dec 17, 2026 (client build fc4e96e).
- Images (`icon_url`) are (c) Nexon and **not** under CC BY. Don't download them (see Option C).

### Other sites checked (Dec 29)
| Site | Result |
|---|---|
| maplestory.watch | Off limits (handoff). Not fetched. |
| meso.watch / MeowDB | No scraping / permission needed (handoff). |
| henesys.gg | Footer: "Unauthorized reproduction or scraping ... is prohibited"; robots blocks /api/, /data/. **No.** |
| ms-classic.com | No terms. Asks you to email before bulk use. Its data comes from OSMS anyway. |
| maplestory-classic.com | Terms allow quotes, not bulk reuse. Its data also comes from OSMS. |
| maplestory.scumlord.studio | No terms or API. Data last rebuilt in October. |
| planet-helper.com | 403; robots blocks AI bots and /gmsclassic/ data. **No.** |
| maplestory.net API | Regular GMS (main game) data, not Classic. |

## Offline test against Jason's confirmed names (all 4 recordings)
- 64 of 64 distinct names found.
  - Deco: 19 of 19, all in `cash_shop.json`.
  - Use, Etc and Equip: all in `items.json`.
- One catch: the tooltip says "Red Hwarang Shirt **(M)**" but the list says "Red Hwarang Shirt" with
  `gender: male`. The game adds " (M)" or " (F)" to gendered regular equips. Rule: try the exact name
  first. If that fails, strip a trailing " (M)"/" (F)" and require a matching gender.
- 50 Cash Shop names have more than one item ID (same name, different item). Fine for a name check.

## Proposed design
New file `item_names.py` (functions only):
- `refresh(folder)`: fetch `meta.json`. Download `items.json` and `cash_shop.json` only if their
  sha256 changed. Keep copies in `data\osms\`. Runs at app start, in the background. Offline means
  use the last copy.
- `load_names(folder)` → {name: [records]}.
- `check_name(names, text)` → `listed` (with item id), `listed_gender` (the (M)/(F) rule), or `not_listed`.
- `suggest(names, text)`: closest listed names (stdlib `difflib`), for typing help.

How the app uses it:
1. **Summary dialog**: each read name gets a mark.
   - ✓ = in the list.
   - ? = "not in list: new item or misread?"
   **A name that isn't listed is never refused.** New NX items on hour 1 of a patch will be "?"
   until OSMS updates.
2. **Typing names**: autocomplete from the list, filtered by tab (Cash Shop names for Deco).
   Catches typos.
3. **Later re-check**: after each list refresh, names saved as "?" are checked again. Any that are
   now listed are marked ✓ automatically. The app shows names still unlisted after an update.
4. **DB**: store `item_id` when the name matches. This gives a stable ID for later market data.
5. **Credit line** in the How to scan tab and the About text.

Optional, decide later:
- A. **Reader tie-break**: when the reader finds 2 possible spellings and exactly one is listed, take
  that one (as ✓). It would read more names without guessing. Off by default, so the
  "0 wrong" property stays easy to see.
- B. **Unknown-letter help**: when one letter is unknown, offer the listed names that fit the known
  letters around it.
- C. **Identify by icon** (no hover needed): compare slot pictures with the list's icons. Icons are
  (c) Nexon and not covered by CC BY. Skip unless Jason wants it for personal use only.

## Hour-1 patch behaviour (why "?" must not block)
- New crate items exist in the client from the patch, but OSMS re-extracts some time after that.
  How long it takes is unknown; the last update was Dec 17.
- So on hour 1: the reader reads as usual. Jason confirms or types names, and they are saved with "?".
  The next list refresh turns them into ✓ or flags a misread.
- The reader may also meet new letters or digits in new names. Typing them teaches the reader.

## Assumptions and constraints
- OSMS stays up and keeps `v1/` stable (the README promises breaking changes go to `v2/`).
- Network use: one small `meta.json` request per app start, plus about 1.5 MB when a file changes.
  Nothing is sent about Jason.
- Screen-pixel rules unchanged: this is a name list from the web, not game files on the PC.

## Cost
$0. Free dataset (CC BY 4.0, credit required), stdlib `urllib`, `difflib`, `hashlib`.

## What was built (Dec 29)
- `item_names.py`: refresh (sha256-gated download into `data\osms\`), load_names, check_name
  (with the (M)/(F) rule), names_for_tab, read_with_list (A), fitting_names (B).
- `tooltip_reader.name_fits(band, name, model, max_unknown)`: does this name draw this band? Known
  letters must match exactly. Learned spacing is strict. Gaps are loose next to a letter that isn't
  learned yet, or whose spacing isn't learned (0–4 px, or 4–9 px with a space).
- `scanner.take_hover(..., names)`: uses A, so a tie-break read gets the high beep. A later unreadable
  hover never overwrites a slot that was already read. `finish(..., model, names)` adds
  `suggestions` per unread picture.
- `inventory_db`: `items.game_id` (added to old databases automatically), set on save;
  `recheck_names` after each list update ("listed" history event).
- `app.py`: "In list" column (✓/?). The list refreshes in the background at start and with an
  "Update item list" button on the How to scan tab, which also shows the credit line and list date.
  Summary: ✓/? on new items. Typing fields get autocomplete from the tab's names, are pre-filled when
  exactly one listed name fits ("Check it"), and otherwise show what fits. A live ✓/? sits next to
  each field.

## Test results (offline, `py test_names.py`, `py test_scan.py`)
| Test | Result |
|---|---|
| Confirmed names in the list | 64 of 64 (Hwarang via the (M) rule) |
| Fair test (learn from other recordings), 88 hovers | reader alone 78; with A 82 (4 tie-breaks); B suggests exactly the right name for the other 6; **0 wrong** |
| B, forget 1 letter of the name (957 cases) | 957 exactly-right single suggestion, 0 wrong, ~12 ms per band |
| B, forget 2 letters (453 cases) | 450 exactly right, 1 right among several, 2 none, **0 single wrong** |
| Deco replay without "N", with list | Nordic Knitted Beanie unread, then suggested alone; 30 of 30 saved with game ids |
| Re-check | item saved while the list lacked it gets its id after the update |
| App offscreen (temp DB) | field pre-filled, 30 ✓ in the list column, status shows list date |

The 4 tie-breaks were not about two spellings. They were names whose spacing for one letter
wasn't learned yet, which the loose gap rule lets the list confirm.

## Next Session Start Here
1. Jason: close the running app and start it again (`start_app.bat`) to get the item list. His 12 saved
   items get game ids at start-up.
2. A whole-tab Deco scan with the new build: check the ✓/? marks and any pre-filled names.
3. Watch for "?" names after the next patch's NX items. "Update item list" re-checks them.
