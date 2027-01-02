# Roadmap: what next, and getting it ready to share (v1, Dec 29, 2026)

Where things stand: a scan reads Deco items live with 0 wrong names in testing. It checks names against
the item list, handles untradeable items, two-line names and sparkle effects, and shows a dark
overlay over the game. Jason wants to share it with friends later, maybe from a website.

## Recommended order
1. **Version control (do first, ~15 min).** The project isn't a git repository yet, so there's no
   history or undo if an edit goes wrong, and nothing to share from. `git init` locally, with a
   `.gitignore` for personal data (`inventory.db`, backups, `settings.json`, `app.log`,
   `recordings\`, `glyphs\typed*.json`, `data\osms\`). Optional: a private GitHub repo (free).
2. **Robustness pass: things friends would hit that Jason works around today.**
   - Tooltip flipped near the screen's right or bottom edge: not handled (biggest gap).
   - Different screen setups: the reader is pixel-exact for 1920x1080 game resolution with UI Size
     "Ideal". Detect anything else at F8 and say so clearly instead of failing quietly.
   - Scrolling more than a page at once: the scan can't link the views. Show a clearer hint in the
     overlay.
   - Other tabs (Use/Etc) with stack counts: out of scope unless friends want them.
3. **Packaging for friends.**
   - One `.exe` built with PyInstaller (free), so friends don't need Python. It still asks for admin,
     because the game hides F8 otherwise. The overlay, item list and reader all go in the exe.
   - Personal data moves to `%APPDATA%\MapleInventory` (database, settings, log), so the exe folder
     stays clean and updates don't overwrite anyone's inventory.
   - A first-run screen: what the app does and doesn't do (screen pixels only, no game input), the
     screen check from step 2, and the ToS note below.
   - Don't ship: Jason's recordings, database, typed names or settings.
4. **Website (optional).** A GitHub Pages site plus GitHub Releases for downloads (free).
   - No Nexon logos or artwork; state "unofficial, not affiliated with Nexon".
   - Keep the OSMS credit line (CC BY 4.0).
5. **Later features.** CSV export; an inventory value / sell sheet, needing a market data source whose
   terms allow it (MeowDB with permission?); a history chart.

## Things to decide or know before sharing
- **Nexon's terms.** Nexon bans "unauthorized third-party software" and says it may scan for
  prohibited programs. The written rule targets software that modifies the game or user experience.
  A screen-only reader is arguably outside it, but Nexon hasn't said so, and other fan overlays say
  the same ("we can't promise how Nexon sees it"). Friends should know this before they install it.
  For certainty, ask Nexon Player Support.
  - This app's safeguards: screen pixels only, no memory or file access, no input to the game,
    captures only between F8 presses.
  - Watch-outs: it runs as admin and polls the keyboard, which an anti-cheat might notice.
- **Windows warnings.** An unsigned exe makes Windows SmartScreen show "Windows protected your PC" at first.
  Friends click "More info → Run anyway". Code signing removes that, but **costs money**: roughly
  $10/month (Azure Trusted Signing) to $100–400/year (certificates). Optional.
- **The reader's letters** come from the game's font. Shipping the learned letter pictures is a small
  grey area. Alternative: friends' copies learn from scratch, with more typing at first.

## Assumptions
- Friends play the same way: Classic World, Windows, 1920x1080, UI Size Ideal, Deco tab.
- Free hosting (GitHub) is enough. No server, no accounts, nothing sent to Jason.

## Cost
$0 for everything above except the optional code signing (~$10/month or more).

## Done Dec 29
- Website question: the app can't run as a website. Browsers can't watch the game screen, catch F8
  over the game or draw over it. A site is only useful as a download page (GitHub Pages + Releases,
  free).
- Git: local repo on `main`, commit name `pr4xis` (set for this repo only), first commit 976d00f
  (26 files). `.gitignore` keeps out the database and backups, settings, log, typed names,
  recordings (410 MB) and data\.
- GitHub CLI 2.108 installed with winget (free). Jason logged in himself (`gh auth login`, normal window).

## Done Dec 30
- Scroll fix: after a full-page scroll (no rows shared with page 1, most items copies of page-1
  items) the scanner took the jump for a sort and dropped page 1. It now reads the inventory
  scrollbar thumb (x = 186 px right of the slots, track (231, 231, 231) from 12 to 187 px down):
  a view counts as "items moved" only if the thumb did not move. Thumb hidden by the cursor =
  never a move. Test: "page scroll" checks in test_scan.py.
- Scroll fix 2 (Jason: "it read items multiple times per scroll"): after a page jump made a
  second part, any view overlapping both parts matched twice and started a third part, so rows
  were counted again (old scanner: 75 slots counted for 60, 97 for 67). Now a view that
  overlaps several parts joins them (hovers follow their slots), the thumb breaks ties, a
  scroll position seen before goes back to the same rows, and once the thumb's pixels per row
  are learned a page jump is placed directly. Test: "Long tab" in test_scan.py.
- UI refresh (Jason: "clumsy to read after a scan, not sleek"):
  - Approve dialog: a header line, cards (new items with rough market value, untradeable,
    marked removed, names still needed), one table of every item in the scan with icon,
    quantity, a coloured change badge (New / Untradeable / Remove / Already owned), value and
    list check. Notes explain partial scans. The log is folded behind "Show scan log".
  - Main window: stat cards (market value, owned, value at risk (click = filter), paid,
    untradeable, not in list); pill tabs; toggle pills for At risk / Group by name / Show
    removed; Update prices is the main button; Mark stamped / Delete / Clear all moved under
    More. A Columns menu hides little-used columns (saved in settings.json as hidden_items /
    hidden_groups). Trend shows "▲ 44%" (full text on hover, sorts by number); Action shows
    "● Sell now" in colour (Hold / Keep in grey).
  - Not checked live yet: rendered offscreen only.

## Done Dec 31
- **Save only hovered items.** The live test still showed extra copies after scrolling: the
  grid reader counted the same items more than once. Until there's a stored item database to
  check against, a scan saves **only slots the cursor rested on** (`SAVE_HOVERED_ONLY` in
  scanner.py; set False to count every slot seen again). The grid reader still follows rows
  for the dots and slot positions. Same-picture slots no longer get a grey "no hover needed"
  ring. "Whole tab" removal only runs if every occupied slot seen was hovered.
- **Page 2 hovers refused (live test, Dec 30 evening).** Two causes, both fixed:
  - Wheel-scrolling with the cursor on the items: the slots are only re-read with the cursor
    off them, so every hover on the new page was refused silently. Now the scrollbar is
    watched while the cursor is on the items: a scroll gives a low tone plus "Scrolled: move
    the cursor off the items once" on the overlay (also on the first refused hover).
  - A page jump repeating a row of page 1 was linked 5 rows *up*. A view is now never placed
    against the direction the scrollbar moved. This is a likely cause of the duplicates too.
  - **Live-tested Dec 30 evening: works.** Long-tab scroll scan saved exactly the hovered items.

- **Chart column + suggestions (Dec 30, late).** Items and grouped views get a "Chart" column:
  a small line of the price over the last 30 logged days (own log, mesos.watch preferred per
  day; sorts by the change, numbers in the tooltip). It shows one dot until more days are
  logged; Cozy's 30-day history can fill it at once when the key comes. "Sell spare" is gone,
  and so is the "N copies" risk flag: holding several copies is normal when swing trading.

- **Value = 7-day typical (Dec 30, late; the user's choice).** One basis per item, not a
  mix of asks and averages. Value, Profit and totals use the median of the daily lowest ask
  over the last 7 logged days (mesos.watch, all within 2 weeks). Until an item has 7 logged
  days it shows mesos.watch's 30-day typical, and the Value tooltip says how many days are
  logged. mesos.watch Merchant has no 7-day figure of its own. Box expected value still uses
  the 30-day typical.
- **List high hint (Listings window).** Just under the 5th cheapest listing, so at most 4
  cheaper listings sell before yours, with the wait at the 30-day sales pace. It warns in
  amber when the item's season ends within 2 weeks or it has few sales.

## Done Dec 31
- **Cozy Markets source** (`cozy.py`, key approved Dec 31). The user enters the key under Scan &
  settings (DPAPI, `cozy_key.bin`, gitignored). The usual-prices and scammer files are fetched
  only when Cozy's 6-hour update is due, with ETag (a 304 is free); 30-day histories once a day
  per owned item, paced under 60 a minute. Local copy in `cozy_cache.json` (gitignored, never
  shared). New **Cozy** column (usual price; tooltip basis, window, weekly sales and listings,
  7-day change; double-click opens the item on Cozy). The **Chart** column draws Cozy's 30-day
  history when it has one, else the own log. The Listings window marks sellers on Cozy's
  scammer list (red = scam, amber = caution). "Prices from Cozy Markets" link in the footer.
- **"Prices updated N min ago"** next to Update prices (refreshed every minute); the tooltip
  gives each source's last check and Cozy's data time and next update.
- **Value = Cozy's 7-day typical (the user's choice, Dec 31):** the median of Cozy's daily usual
  price over its last 7 days (at least 4 priced days). Without it, the mesos.watch 7-day
  (median daily lowest ask, once 7 days are logged), else the 30-day typical. The Value
  tooltip names the basis and shows the mesos.watch 7-day as a cross-check.
- **"Value from" column** next to Value: "Cozy 7d" (blue), "mesos.watch 7d" (orange), or
  "<source> 30d" (grey), so each value names its source. With `value_checks` and the sale
  price from Mark sold, each source can later be scored against the user's real sales.
- **Cross-check log:** `value_checks` gets one row per owned item per day: Cozy 7-day, Cozy
  usual, mesos.watch 7-day (and how many days it has), 30-day typical, cheapest ask. This is
  the data for the comparison below.

- **Renamed MIMS (MapleStory Inventory Management System) with the user's logo and a
  fantasy-MMORPG theme:** dark wood panels, parchment text, gold trim, maple orange, Georgia
  titles and tabs, Cambria numbers. Logo in the header and on the Scan & settings page;
  chest and bag medallions (cut from the logo) on the Market value and Items owned cards;
  window and taskbar icon `assets/mims_icon.ico` (chest at 16-32 px). Chart colours
  re-validated on the new panel (all checks pass).

- **No seasons (the user's call):** holiday-themed items get reused all year with palette
  recolours, so the season guesser, the Season column, "season ends soon" Sell now and the List
  high season warning are removed. Plan: PRICING-PLAN.md (waiting for OK).

### Next for prices: compare the two 7-day figures, then a better model
Once the mesos.watch 7-day exists (about 7 days of daily updates, so around Jan 7), compare it
with Cozy's from `value_checks`: how far apart they are, which one leads, and which better
predicts the next week's prices and the user's spot checks and real sales. The winner, or a
weighted blend, becomes Value, and these rows train the model-based suggestions (with Nexon
news as inputs, see "Later" under Plan v2).


## Done Dec 31 (pricing plan v3, see PRICING-PLAN.md)
- **Columns grouped by job:** Worth (Value, Value from) / Trend (Cozy) (Cozy usual with its
  basis "· listed 1w", 7d, 1d, Chart with the last 7 days shaded) / Market now (Lowest ask,
  vs worth, Supply, List at) / Action, then your own columns. The 7d trend is Cozy's
  change_7d, no longer the ask against the 30-day typical (kept in the tooltip).
- **Action rules v2:** Sell now = it moves (30+ sales in 30 days or 7+ a week), the lowest ask
  is 10%+ over worth and the 7d trend is up; Watch = 7d -10% or worse; else Hold. The own-log
  Sell / Buy zones no longer override it. Watchlist deal = target or Buy zone (15%+ under
  worth, not falling).
- **List at = the selling playbook** from live listings: listings not seen in 15 min,
  scammer-listed sellers and an outlier lowest (10%+ under the next four) are skipped; quick
  sale under the lowest, top 3 (and top 5) overnight while rising, near worth for slow items.
  The cell names the case. Sell now items get their listings in the background at most every
  10 min (8 a refresh, while 200+ calls are left today). Replaces List high.
- **Box (case) cost basis:** Boxes have "Sold as" (the case's market name, priced like any
  item) and "Opened"; items link with More > Came from box... Opened x case price is split
  over the linked items by worth and counts as their cost (pure items included). Box column
  and Profit tooltip explain it.
- **Data for the model:** `cozy_snapshots` (every Cozy file, all items, local only),
  `ladders` (price summaries, no sellers), `value_checks` extended (change, basis, sales,
  listings, Action shown), Mark sold asks which rung it was listed on.
- Not checked live yet: rendered offscreen with fake data only.

## Plan v2 (decided Dec 30, evening)
Re-scoped after Snail Street (snailstreet.finance) launched: it beats this app on forecasts
and crowd-sourced data, but its screen reader is weaker (the user's judgment). This app leans
into **managing and selling one's own inventory**: a reliable scan, live mesos.watch data and
private local data. Not "predicting the market".

Order:
1. **Live test** what's built but untried in game: long-tab scroll fix, UI refresh,
   mesos.watch features with the token saved, sorting mid-scan.
2. **Spot-check dialog** (SOURCE-COMPARE-PLAN.md step 2): type the lowest FM price seen;
   both sources are snapshotted at that moment. Starts the source comparison before the Cozy
   key arrives, and tracks whether "Sell now" was right for the January mesos.watch decision.
3. **Mesos and net worth:** read the mesos number at the bottom of the inventory window
   during each scan (needs a digit reader for that box). Net worth = mesos + item value,
   charted on the Value tab.
4. **Sell list:** one screen of what to put in the shop today (Sell now / Sell spare), with
   List at prices and supply; tick items as they sell to mark them sold with the price.

Later, once there's enough history: **suggestions by model, not fixed rules.** Fit the
Action labels on the logged price history (own log plus Cozy's), and feed in Nexon news
(patch notes, event and cash-shop announcements, typed or pasted by the user) as model
inputs. Until then the rules in `portfolio.action` stay simple and explainable.

Parked until there's a reason: Owl / FM shop reading (only if typing spot checks becomes the
bottleneck), robustness for other screen setups and edge-flipped tooltips (matters for
friends), packaging, CSV export (trivial, any time). Cozy Markets source: when the key comes.

## Next Session Start Here
- Repo is public (Dec 30), commits use the GitHub noreply address. Commit and push after
  each change.
- Follow "Plan v2" above: step 1 (live test) first, then build steps 2-4 in order.
- Live test, Dec 31: scans now save hovered items only. Re-test a long-tab scroll scan;
  "New items" should equal the number of items hovered.
- Cozy Markets key: applied Dec 30. When it arrives, the user pastes the rules and API docs
  (the site refuses automated reading), then build per SOURCE-COMPARE-PLAN.md.

## Done Dec 31 (automatic boxes)
- **Crate lists from Nexon's news** (`crates.py`): Classic World Cash Shop posts, read from
  Nexon's public news feed (index once a day, each post once). Crates become boxes, items link
  to their crate by themselves, each item costs one crate price (Cozy / mesos.watch price of
  the crate). First real run: 5 crates, all 26 owned names matched. Listings window sortable.
- **Official crate rates** from each update's "reward rates" post: chances for all 6 crates;
  every owned item has its crate and rate.
- **Typed box costs win; stamp costs:** Aurora crate = 20 stamps x your stamp value (Boxes tab).
- **Profit vs From (Dec 31):** Profit only when a price paid is typed (sale less the 3% shop fee,
  less the price paid; the fee also applies to totals). Up front, a From column shows the box
  ("Holiday MFC") with profit vs one box price on hover, "Drop" for non-NX items, or "Bought".
- **Fees in the List at profit (Dec 31):** shop 3%, trade to a player 5%. List at's tooltip
  shows what you keep each way and the profit vs the price paid / box / drop; the Profit column
  is now the profit at the List at price after the 3% shop fee (Value when there's no List at).
  Mark sold asks shop or trade, and realised profit uses that fee (`sold_via`).
- **Ask yesterday + inventory at List at (Dec 31):** a Market now column with the last lowest
  ask logged yesterday (today's change on hover). Inventory totals and Value over time now count
  each item at its List at price (non-outlier lowest ask playbook; worth when there's none),
  with what you keep after the 3% fee and the worth total alongside (`value_history.worth`).

## Done Jan 1 (model groundwork)
- **Housekeeping:** the old pre-rewrite git bundle (it held the Gmail) deleted from the scratchpad.
- **News as it drops** (`news.py`): every Classic World post from Nexon's news feed, index checked
  hourly; each post read once for the item names it mentions; crate sale windows (start / end)
  from Cash Shop posts. News tab in the app.
- **Background collector** (`collector.py`, Windows scheduled task "MIMS collector", hourly,
  no admin): Cozy 6-hourly files into `cozy_snapshots` even with MIMS closed, news, a one-time
  30-day Cozy history for the 300 busiest items (30 calls a minute, half of Cozy's limit),
  and the model once a day.
- **Model bench** (`model/`): a feature table (trends, supply, crate life cycle, news), ridge and
  gradient-boosted trees, a walk-forward backtest against hold / momentum / reversion after
  fees, a news check (moves around crate starts / ends and patches), forecasts table and
  `model/out/report.md` (local only). Forecasts stay "experimental" until a horizon says GO.
- **Market tab:** the 300 busiest items, owned or not: 1/3/7-day moves, 3/7-day forecasts with
  reasons, crate state, news, swing-candidate filter, Watch selected.
- **No 1-day swings (Jan 2, the user's call):** horizons 3 / 7 / 14 days; Market tab 3d/7d/14d
  moves and forecasts; swing candidates come from patch / event news in the last 7 days (and
  forecasts only once their horizon passes the backtest).
- **Wider universe (Jan 2):** top 500 by mesos traded + every NX item selling 10+ a week (700
  items); 504 more histories fetched by the scheduled task (804 total). "Is NX" model input, NX-only
  Market filter, and an NX section in the report (how often holds cleared the fees; models
  scored on NX only).
- **More data (Jan 2, MODEL-PLAN v3):** history for every Cozy item (~1,830; followed items
  first), every Classic news post read once (back to May 2025), new inputs (whole-market and
  item-type trends, listings over 3 days, crate reruns). The model trades only the followed
  items. mesos.watch hourly logging (F) is scoped, not built.
