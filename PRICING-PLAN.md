# Pricing plan v3: which number comes from where, how to price a sale, then a model

Status: **v3, approved and built (Dec 31, 2026)**: Part A, Part B and the box cost basis are
in the app; Part C waits for data. v2 added the user's selling playbook (fresh, non-outlier
listings; top 3-5 overnight) and kept seasons as a flag only; v3 adds the box (case) cost.

## Box (case) cost basis (the user, Dec 31)
NX items come out of cases, and the case has a market price of its own: holiday cases still
trade and are rising now that the Cash Shop no longer sells them. That price is the **base
cost** of what came out, scaled by how many cases were opened.
- Each box in the Boxes tab has **Sold as** (the case's market item name) and **Opened** (how
  many you opened). The box price is the case's Value (Cozy 7-day first, then mesos.watch);
  if it doesn't trade, the cost typed in is used.
- Items are linked to their box with **More > Came from box...** (a Box column shows it).
- **Cost = opened x box price**, split over the linked owned and sold items **by their worth**
  (equal shares if none is priced). Removed items take no share.
- An item's cost for profit is: a price paid if typed (flip / investment), else its box share,
  else 0 for pure items. So a pure item from a case now shows profit against the case's cost.
- Because the case price moves, the cost basis moves with it: it is "what the cases would
  sell for now", the opportunity cost of opening them, not the mesos spent back then.

## Seasons: a flag, not a rule (the user's call, Dec 31)
With palette recolours, holiday-themed items are reused all year: Santa Girl Overall sells
because it is the only short monotone dress, not because it's Christmas. The Season column
stays as a grey flag (guessed from the name, or typed in Tags), but **no rule acts on it**: not
Action, not List at, no "usually drops" warning. It is kept as a candidate model input and only
matters if the model finds that it does.

## The user's selling playbook (Dec 31)
- **Check the whole ladder, not just the lowest ask.** The recent listings show at a glance
  whether the lowest is an outlier (far below the rest, maybe bait) or only a small undercut.
- **Sell at the lowest only if the item moves, and only against a fresh lowest:** a listing
  seen in about the last **15 minutes**. Anything staler is usually already sold, so it doesn't
  set the price.
- **Still climbing? Price inside the top 3-5** lowest listings before setting up the shop to
  log off overnight: the cheaper ones and new ones get bought first.

## Why
In the live app, one row mixes four kinds of number without saying so. Example, Santa Girl Overall:
Value 225,000 (Cozy 7-day median), Cozy 249,999 (Cozy's usual price, basis and window not
shown), Lowest ask 250,000 (mesos.watch, live), List at 248,000 (just under the lowest ask),
Trend ▲47% (cheapest ask vs mesos.watch's **30-day** typical, too slow for these trades), and a
Chart (Cozy's 30-day history). The row is hard to read, and Trend and Action rest on the
30-day figure.

## What each source is good at
| | Cozy Markets (free key) | mesos.watch Merchant (paid) |
|---|---|---|
| History | 30 daily usual prices per item | none; the app logs its own |
| Freshness | new file every 6 h | live, every 15 min at most |
| Now | usual (listed or sold; day / 3 days / week), weekly sales and listings | cheapest ask, listing count, 30-day sales, live listings |
| Coverage | 1,815 items (all 26 owned names) | owned items with a game id |

**Rule of thumb:** Cozy for **worth and trend**, mesos.watch for **right now** (selling).

## Part A: values and columns (build first, about one session)
1. **Group the columns by job**, with clear headers:
   - **Worth:** Value (Cozy 7-day, as now) and Value from.
   - **Trend (Cozy):** 7d % (Cozy's change_7d), 1d % (from its history), Chart (30 days, the
     last 7 shaded).
   - **Market now (mesos.watch):** Lowest ask, vs worth (lowest ask against Value, in %),
     Supply (hours of listings at the sales pace), List at.
   - **Action**, then your own columns (category, price paid, profit...).
2. **Trend comes from Cozy's 7-day change**, not from the ask vs the 30-day typical. The old
   figure stays in the tooltip.
3. **Cozy column shows its basis:** "249,999 · sold 1d" or "· listed 1w", so you can see how
   strong the number is.
4. **"vs worth" replaces the premium idea:** lowest ask 250k against a 225k worth = +11%. That
   is the "is now a good moment to sell?" signal.
5. **List at follows the playbook** (from the live listings, see "Listings data" below):
   - Ignore listings not seen in the last **15 minutes** (probably sold).
   - **Outlier check:** if the lowest fresh ask is more than 10% under the median of the next
     four, it's an outlier (shown with a warning and checked against Cozy's scammer list) and is
     skipped. A gap of a few percent is an ordinary undercut and counts.
   - **Quick sale** (the item moves, e.g. 30+ sales in 30 days): just under the lowest fresh,
     non-outlier ask.
   - **Overnight** (the 7d trend is up): two prices, just under the **3rd** and the **5th**
     lowest fresh asks (List high becomes "Top 3 / Top 5"), with the expected wait at the
     sales pace.
   - **Slow item:** no undercut advice; list near worth and expect a wait.
   - The List at cell says which case applied and how fresh the ask it used is.
6. **Action rules v2** (interim, until the model is ready), all explained in the tooltip:
   - **Sell now:** sells easily, asks are well above worth (vs worth >= +10%) and the 7d trend
     is up.
   - **Watch:** 7d trend <= -10% (falling).
   - **Hold:** everything else (several copies are fine, as decided Dec 30).
   - **Buy zone** (watchlist only): lowest ask <= worth -15% and not falling.
   Thresholds are first guesses. Part B's data tunes them; Part C replaces them.

### Listings data (what's needed for the playbook)
- mesos.watch's listings call gives each listing's price, shop, seller and `listed_at`. The 15-minute
  rule needs **when each listing was last seen** (still up), which may be a different field.
  From Dec 31 the app writes the listing field names (names only) to app.log the first time
  the Listings window opens, and reads a last-seen time if one exists. If there is none, use
  the prices call's `cheapest_where.seen_at` for the lowest and `listed_at` as a stand-in.
- **Call budget:** listings cost one call per item (1,000 a day). They are fetched when you open
  Listings or the sell view, and for items whose Action is Sell now, at most every 10 minutes
  while the app is open. That is about 150-300 calls on a busy day; the batched prices call
  stays as it is.

## Part B: collect the data a model needs (start with Part A, runs by itself)
- **Whole-market snapshots:** each time Cozy publishes (every 6 h), save every item's usual,
  basis, window, weekly sales and listings to a local table (`cozy_snapshots`). That is one
  request we already make, and it builds history for all 1,815 items, not just owned ones.
  Local only, never shared (Cozy's rules allow a local copy, not redistribution).
- **Daily per owned / watched item** (`value_checks`, extended): Cozy 7-day, change_7d, usual,
  mesos.watch cheapest, listing count, 30-day sales, the mesos.watch 7-day (from Jan 7), the
  Action shown that day.
- **Outcomes:** Mark sold already stores the sale price and date. Add "listed at", "listed on"
  and **which rung you listed on** (lowest, top 3, top 5, other), so the model can learn how
  long each pricing choice takes to sell and how much it gets.
- **Listing ladders:** when listings are fetched, keep a compact summary (lowest fresh ask, the
  2nd, 3rd and 5th, how many are fresh, and the outlier gap), not the sellers. That shows how
  fast ladders clear, which is what the overnight top 3-5 bet depends on.
- **News and events (by hand):** a small Events list (date, type such as event start or end,
  cash-shop rotation or patch, and the items or tags it touches). Typed or pasted by you;
  never scraped.

## Part C: the model (once about 4 weeks of data exist, around late January)
- **What it predicts:** each item's change in worth over the next 7 days (and the chance it
  drops more than 10%). Actions follow from that: a predicted drop means Sell now, a rise
  means Hold, and for the watchlist a dip that should recover means Buy.
- **Inputs:** 1d / 7d / 30d trend, vs worth, supply, weekly sales, listings change, ladder shape
  (lowest vs 2nd / 5th, how many fresh, outlier gap), item type, day of week / month, the
  season flag, events in the window, and the gap between Cozy and mesos.watch. The season flag
  only stays in if it improves the backtest.
- **Second target for List at:** for a listing at a given rung (lowest / top 3 / top 5), how
  long until it sells and at what price, learned from your sales and the ladder summaries.
  It replaces the fixed playbook only if it beats it.
- **Method:** start small and explainable: a regularised linear model, then gradient-boosted
  trees (scikit-learn, free) if they beat it. Walk-forward backtest (train on past weeks, test
  on the next) against rules v2 and "always hold".
- **Shown as:** the model's Action next to the rule's, with its expected 7-day change and the
  top reasons. It replaces the rules only if it wins the backtest and agrees with your real
  sales.
- **Source check (from Jan 7):** compare Cozy 7-day with mesos.watch 7-day: gap, which one
  moves first, and which better predicts next week and your sales. The better one (or a blend)
  becomes Value.

## Assumptions
- Windia only (Cozy's default world). Deco and Cash items mostly; equipment stats are ignored.
- Cozy keeps its 6-hour files and fields; its usual price is an estimate (its own rules say so).
- 4 weeks of whole-market snapshots (about 110 files) is enough for a first model. Fewer
  outcome labels exist for owned items, so the whole market is what the model learns from.

## Constraints
- Screen pixels only for the game; prices only from the two APIs with their rules. No
  scraping of any site (Snail Street, maplestory.watch, Cozy or mesos.watch pages).
- Cozy: go easy (we fetch only when a new file is due), don't share or resell the data.
- mesos.watch: 1,000 calls a day, 60 a minute; current use is far below.
- Windows, Python 3.14, stdlib plus free packages (scikit-learn when Part C starts).

## Cost
- Cozy: free. scikit-learn: free. Storage: about 175 bytes x 1,815 items x 4 a day, roughly
  1.3 MB a day before compression, about 40 MB a month in SQLite. Fine, and it can be trimmed.
- mesos.watch: the existing Merchant plan (about $10 a month more than before). Decision due
  at the end of January; Part C's source check feeds it.

## Decisions (Dec 31)
1. Part A as written: approved, with the default thresholds (10% / 15%, 15 minutes, 10% outlier
   gap, "moves" = 30+ sales in 30 days or 7+ a week on Cozy). Built.
2. Part B snapshots: approved. Built.
3. Box cost basis: added by the user; built as above (split by worth).

## What was built (Dec 31)
- Columns grouped Worth / Trend (Cozy) / Market now; 7d from Cozy's change_7d, 1d from its
  history, Chart shades the last 7 days, Cozy usual shows "· listed 1w" / "· sold 1d".
- "vs worth" column; Action rules v2 (`portfolio.action`); the own-log Sell / Buy zones no
  longer override Action. Watchlist deals = target or Buy zone.
- List at: `tracker.playbook` from live listings (the Listings window, plus Sell now items
  refreshed in the background at most every 10 min, 8 a refresh, only while 200+ calls are
  left today); otherwise `tracker.sell_advice` from the prices call. The cell says the case
  ("· quick", "· top 3", "· slow"). Listing freshness uses a last-seen time if mesos.watch
  sends one, else `listed_at`.
- Tables: `cozy_snapshots` (every Cozy file, local), `ladders` (price summaries, no sellers),
  `value_checks` extended (change, basis, sales, listings, the Action shown), items gain
  `box_id` and `listed_rung`, boxes gain `market_name` and `opened`. Mark sold asks for the
  rung (lowest / top 3 / top 5 / other).
- Not built yet: the Events list (news by hand); "listed at / listed on" for Mark sold.

## Automatic boxes (built Dec 31)
The user: boxes should fill themselves, not be typed in.
- **Crate lists from Nexon's own news** (`crates.py`). The news pages load their text from a
  public JSON feed on Nexon's CDN (`g.nexonstatic.com/maplestory/cms/v1/news` for the index,
  `/news/{id}` for a post): the address the site's own script uses. robots.txt for
  nexon.com/maplestory is "Allow: /"; no web terms against it were found (the only terms
  found are a mobile-app EULA). Going easy: the index at most once a day, each Classic World
  Cash Shop update post once, one request at a time 2 s apart, plain User-Agent, on demand
  with the prices refresh. Only the crate sections' text is kept (`crates_cache.json`,
  gitignored).
- **Parsing:** a crate's list starts at "contains one random ... from the below list" (its name
  is the line before) and ends at the next sale item's dates. Item names are matched against
  equipment names (OSMS list + Cozy's items, game id < 2,000,000), longest first, so words
  like "Pillow", "Aurora Stamp" or "Apple" don't count.
- **Official rates** (the user's pointer, Dec 31): each update links "See all the reward rates
  for this item here", a separate post (`/general-posts/{id}` in the same feed) with an Item
  Name | Rate table. Each rates post is read once. The latest rates post per crate replaces
  the box's item list and chances; a rates post titled "... Crate" also creates its crate if
  the update's wording was missed (Black Friday).
- **First real run (Dec 31):** 11 update posts + 7 rates posts (18 requests), 6 crates, all
  with official rates summing to 100% (Mystery Fashion Crate, Founder's, Aurora, Halloween,
  Black Friday, Holiday). **All 26 owned names matched a crate and a rate** (e.g. Santa Girl
  Overall 1.5% Holiday, Black Cat Beanie 5% Aurora, Dark Seraphim 1% regular crate). Cozy prices the Holiday crate (242,000) and the regular one (~119,000);
  Founder's, Halloween and Aurora have no market price, so their items get no cost until one
  appears or a cost is typed.
- **Boxes and links:** each crate becomes a box (market name = the crate's name, note "From
  Nexon's news" with the post link). Items not linked yet are linked to the crate listing
  them (the latest crate released on or before they were first seen, if several do).
  "Came from box... > (not from a box)" is kept (stored as box 0); typed chances survive.
- **Box price, what you type wins (the user, Dec 31):** a mesos cost typed in, else the
  box's cost in **stamps x the stamp value** (one setting: mesos per Aurora Stamp, the going
  trash-NX rate; the Aurora crate is 20 stamps, filled in automatically), else the crate's
  market price (Cozy 7-day first).
- **Cost:** a crate gives one item, so **each linked item costs one crate price**. A typed
  "Opened" count above the linked items (crates turned into stamps or thrown away) adds the
  extra crates' cost, shared by worth.
- **Calls:** crate contents (hundreds of items) are priced from Cozy's file we already have,
  never looked up one by one on mesos.watch or MesoWatch. The expected value per box now
  averages over the priced items.
- **MeowDB:** not used. Its terms (Oct 29, 2026) forbid bots and scrapers without permission
  and its robots.txt blocks ClaudeBot; permission is by email (contact@meowdb.com).

## Next Session Start Here
- Restart the app on the new code (the database gains its new columns on start).
- Boxes fill themselves on the first prices refresh (Nexon's crate lists). Check the Box
  column and Profit tooltips; fix any wrong crate with More > Came from box...; type a cost
  for crates with no market price (Founder's, Halloween, Aurora) if you want one.
- Open Listings once, then check app.log for "mesos.watch listing fields:" to see if listings
  carry a last-seen time (the 15-minute rule uses `listed_at` until then).
- Watch the "· quick / · top 3" List at cases and the Sell now calls against real sales; tune
  thresholds in `portfolio` (SELL_ABOVE_WORTH, FALLING_TREND, LIQUID_SALES*) and `tracker`
  (FRESH_MINUTES, OUTLIER_SHARE, DEAL_SHARE).
- Still to build from Part B: the Events list; Mark sold "listed at / listed on".
- Around Jan 7: first Cozy vs mesos.watch 7-day comparison from `value_checks`.
- Late January: Part C backtest (needs `cozy_snapshots`, `ladders`, sales with rungs); the
  mesos.watch plan decision.
