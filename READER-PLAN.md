# Tooltip reader: findings and plan (v1, Dec 29, 2026)

Status: **approved and built (Dec 29, 2026).** See "Results" below.
Source recording: `recordings\20261229_042713` (33 hovers, 64 frames, Deco tab, windowed 1920x1080).

## What the frames show

### Scaling
- The game draws at true 1920x1080. Text and icons are sharp, single-pixel edges with no blur or
  stretching, so the handoff's "stretched 1366x768" worry does not apply to this setup.
- The inventory window is about 205x285 px, the normal size for Classic, so the UI Size is probably
  the default. Not confirmed with Jason.

### Tooltip layout
- Two tooltips appear side by side: the **hovered item** on the left and an **equipped comparison**
  (the item worn in that slot, e.g. Angel Halo) on the right. The reader must take the left one only.
- The name line is a cyan bullet followed by the name in **bold white pixel font** (pure white, dark outline).
  Its position relative to the cursor is nearly fixed (bullet around cursor + (11-12, 35-36) px).
- The tooltip background is **see-through** dark navy, so game scenery and the inventory show behind it.
  Pure-white pixels (all channels > 235) still pick out the name cleanly.
- The two pictures of each hover agree, and the name pixels are identical across different hovers of
  the same name (Heart Sunglasses, Heartbreaker Lips, Pink Elephant Slippers, Santa Girl Overall).
  So exact glyph templates should work, with no fuzzy OCR needed.
- The tooltip also shows a 2x icon with no cursor over it (useful for learning icons), the type
  ("Type: Hat"), and trade rules ("cannot be traded once equipped", Aurora Stamp note).
- The mouse cursor is captured too; it sits over the hovered slot's icon, not over the tooltip.

### Slot grid
- Deco tab: 5 columns x 6 visible rows, with a scrollbar (more rows below).
- Slot pitch is about 36 px across and 34-35 px down, judged from the cursor positions. Exact edges get
  measured when building the reader.
- `grid.png` gives a clean icon of every slot with no cursor or tooltip, which suits icon matching.
- Every icon has a red "C" badge; row 2, col 2 (Snow Bear Beanie) has a blue badge instead.

### Quantity digits
- Every Deco slot shows a small **"1"** at the bottom left. Nothing in this recording was stacked, so
  there are no multi-digit samples yet. Open question: do Deco items ever stack?

### Recorder behaviour seen
- Hovers 02 and 05 have only the first picture: the cursor drifted more than 3 px, so it counted again
  as 03 and 06 on the same slot. This confirms the handoff's rule to count slots, not hover events.
- Hover 01 was the cursor resting off the inventory before the start, so it is not an item.

### Names read (by eye, for Jason to confirm; these become the test labels)
Row 1: Heart Sunglasses, Black Cat Beanie, Black Cat Beanie, Sky Blue Cat Beanie, Orange Cat Beanie
Row 2: Nordic Knitted Beanie, Snow Bear Beanie, Santa Beard, Heartbreaker Lips, Heartbreaker Lips
Row 3: Choco Candy Cookie, Blank Eye Patch, Blank Eye Patch, Snow Earrings, Snow Earrings
Row 4: Christmas Padded Jacket x3, Snowman Padded Jacket x2
Row 5: Snowman Padded Jacket, Loose Fit Sweater, Splash Choco Boy, Santa Girl Overall x2
Row 6: Santa Girl Overall, Pink Elephant Slippers x2, Fluffy Slippers, Chocolate Ribbon

Lookalikes are present: Christmas vs Snowman Padded Jacket (similar red jackets), and the cat beanies.

## Proposed plan: tooltip reader
Plain standalone functions, in a new `tooltip_reader.py`. Python + Pillow, plus **numpy** (free) for speed.

1. `find_tooltip(frame, cursor)`: find the hovered tooltip's box by its navy border near the cursor and
   ignore the comparison tooltip. Fall back gracefully if the game flips tooltips near a screen edge.
2. `name_mask(tooltip)`: keep the pure-white pixels on the name line and crop to them.
3. Glyph templates: harvest one template per letter from these recordings, using the confirmed names
   above as labels. Save them to `glyphs\` (PNG + JSON) so missing letters can be added later.
4. `read_name(mask)`: match templates left to right, exact or near-exact only. If any part doesn't match,
   return None (never guess).
5. `read_hover(frame_a, frame_b)`: accept a name only if both pictures read the same.
6. `test_reader.py`: run on all 64 frames and report the count read correctly vs the labels, plus every
   failure with its picture.

Not in this step: icon matching, the slot grid and scrolling, the database, the app.

Separate small fix: switch the recorder's trigger from Enter to F8 via `GetAsyncKeyState`, with
`start_recorder.bat` asking for admin. Tested: F8 is seen this way only when running as administrator.

## Jason's answers (Dec 29, 2026)
- Names above are correct (now in `recordings\20261229_042713\labels.json`).
- Deco items always stay at 1, so no quantity reading in v1.
- numpy approved. Running as administrator approved (recorder now, app later).
- Prefers smaller test samples in future (default test uses 8 hovers; future recordings ~10 hovers).
- He normally plays on the **1920x1080 primary monitor**; the windowed game on the 1440p monitor is
  only for testing. Not yet tested on the primary: if it runs exclusive fullscreen there, captures may
  come out blank (the recorder detects that).

## Results
Built `tooltip_reader.py` (functions only), `test_reader.py`, `glyphs\glyphs.json` (+ `glyphs.png`).

What changed from the plan: letters can't be cut at empty columns. 'K' and 'h' have a 1-column gap
inside them, and some neighbours touch ("tt", "ma", "at"). So the reader stores one exact picture per
letter and reads left to right, accepting a word only if exactly one reading fits. Learning starts from
words whose runs are clearly separate, then fills in unknown letters between known ones. Spaces are gaps
of 5+ columns (letters are 0-4 apart, words 5-7).

| Test | Result |
|---|---|
| Holdout (learn from odd hovers, read all 31 even-hover pictures) | 29 correct, 2 rejected, **0 wrong** |
| Both pictures must agree (15 even hovers) | 14 accepted, all correct |
| Saved glyphs, all 62 pictures (in-sample) | 60 correct, 2 rejected, 0 wrong |
| Hover 01 (no item under the cursor) | None, as it should be |
| Speed | about 8 ms per picture |

The 2 rejections are "Fluffy Slippers": lowercase 'f' only appears as the touching pair "ff", so it
can't be learned yet. Any name with an unseen letter is rejected, not guessed.
Letters known: `BCEFGHJKLNOPRSabcdeghiklmnoprstuvwy` (35). Missing: A D I M Q T U V W X Y Z, f j q x z,
digits and punctuation (e.g. quotes in `"Black Tie..."`).

Also done: the recorder now uses F8 via GetAsyncKeyState and asks for admin itself (`--console` for the
Enter mode without admin). RegisterHotKey code removed.

### Update, later Dec 29: Use tab, spacing model
- Two Use-tab recordings: `20261229_044524` (39 hovers, old recorder) and `20261229_044801` (17 hovers,
  new recorder). Labels were read by Claude from the frames, **pending Jason's confirmation**.
- The dot and name sit in the same place in the Use tab, so the reader works there unchanged.
- Recorder fix for stray beeps: it saves a hover only if the tooltip's dot is found and both pictures
  have the same bright name pixels. The old recorder saved 6 empty hovers in `044524`; the new one, 0.
- **First wrong reads** appeared: "Sap of Ancient Tree" read as "Sap of AncientTree", because a fixed
  5-column space rule fails before capital T. Fixed with a spacing model: gap = right[letter] +
  left[next letter] (+ 4 columns for a space), learned by least squares. It fits all 2,309 measured
  gaps exactly. The reader now rejects any gap that is neither "normal" nor "normal + space".

| Cross test (learn from two recordings, read the third) | Result |
|---|---|
| Learn Deco + Use 044524, read Use 044801 (34 pictures) | 32 correct, 2 rejected, **0 wrong** |
| Learn Deco + Use 044801, read Use 044524 (64 pictures) | 50 correct, 14 rejected, **0 wrong** |
| Holdout within Deco (31 pictures) | 29 correct, 2 rejected, **0 wrong** |

Jason confirmed the Use-tab labels.

### Update: fullscreen on the primary monitor (Equip tab)
- Jason plays **fullscreen 1920x1080 on the primary monitor**. Captures there are **not blank**, and the
  frames match windowed exactly: same sharp pixels, dot and name position. Recording `20261229_045324`
  (6 hovers). Equip tooltips have the same name line; the comparison tooltip's name is orange.
- Cross test (learn from the 3 windowed recordings, read fullscreen): 5 of 6 hovers read correctly,
  1 rejected ("Red Hwarang Shirt (M)": parentheses not seen yet), **0 wrong**.
- The saved model is learned from all 4 recordings: 48 characters including `( ) ' - :`, spacing fits all
  2,453 gaps, and it reads all 172 labelled pictures (in-sample). Still missing: I Q V X Y Z, j q z, digits.

## Assumptions and constraints
- Windows 11, Python 3.14, game windowed at 1920x1080 on the 2560x1440 monitor, default UI size.
- Screen pixels only; no game process access or input (handoff safety rules).
- Letters not in these 33 names (e.g. Q, Z, digits, quotes such as `"Black Tie..."`) will be unknown
  until seen; the reader reports them instead of guessing.

## Cost
$0. Pillow and numpy are free; no paid services or APIs.

## Open questions for Jason
- Answered: UI Size is Ideal. Label 01 of `recordings\20261229_045324` ("Red Hwarang Shirt (M)") confirmed.

## Next Session Start Here
1. Reader is in good shape (0 wrong names in every fair test). Remaining letters will come from use.
2. Teach the app to learn new letters as it goes: when a name is rejected, show the name picture and
   let Jason type it, then call `learn_glyphs` with it. Never fill in a name without his confirmation.
3. Then icon matching and the slot grid (handoff "Next steps" item 5).
