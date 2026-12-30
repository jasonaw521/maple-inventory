# Inventory value and market companion: plan (v2, Dec 30, 2026)

## v2 decisions (Jason, Dec 30)
- **Sorting** means in-app sorting and filtering, organised as **tagged categories**:
  - the game tabs (Equip, Use, Etc, Deco…);
  - **plus categories for how the item was acquired**, which decides how profit is counted.

| Category | What it is | Cost basis | Profit shown as |
|---|---|---|---|
| **Flip** | Bought with mesos to sell for more | mesos paid | sale − mesos paid (− FM fee) |
| **Held: pure** | Monster drops, opened NX boxes, gifts: no mesos paid | 0 mesos (NX/$ spent can be noted separately) | the whole sale = "pure" meso profit |
| **Investment** | Bought (mesos or NX) to hold for a later peak | what was paid | value now vs paid, and days held |
| **Keep / use** | Not for sale (worn, collection) | n/a | left out of the value-at-risk list |

  - The app **suggests** a category from what it already knows: source "crate/box/drop" →
    Held: pure; source "bought" with a meso price → Flip. You confirm or change it, and can
    add your own tags.
  - New **Category** column, a category sidebar/tabs next to the game-tab filter, and totals per
    category (cost, value, realised and unrealised profit).
- **Price data:** Jason wants to look into the **paid mesos.watch API**.
  - Its pages **refuse automated reading** (HTTP 403 on /api, /terms and /plans, Dec 30).
    Not worked around.
  - A web search confirmed:
    - The API comes with the paid **Merchant** and **Tycoon** plans.
    - API calls use no credits; alerts use 1 credit each.
    - Plans renew monthly.
    - The site itself is free to browse.
  - Still unknown: the $ price, **NX / cash item coverage**, and the terms for use in a desktop
    app.
  - Jason checks those pages in his browser (or pastes them) **before anything is bought**.

Jason's goals:
- Cleaner inventory management, and never losing value anywhere in the inventory.
- A companion for investing and swing trading.
- For NX items bought with real money: suggest **when to sell**, from market trends (peaks and
  upticks). Likewise downturns and buy opportunities.

## The deciding constraint: where prices come from
The app can only be as smart as its price data. Sources, from the handoff's checks:

| Source | Can the app use it? | Cost |
|---|---|---|
| maplestory.watch | **No.** Its terms ban apps and AI. | n/a |
| meso.watch | No scraping without permission. | ask them |
| MeowDB / NiaDB | API only with **emailed permission**. | free if granted |
| mesos.watch | Official API on paid plans (Merchant: 1,000 calls a day, 90 days of sales). NX coverage and plan price not checked. | **paid**, unknown $ |
| **Your own in-game observations** | **Yes.** Screen pixels from the Free Market / Owl of Minerva search window, read the same way as tooltips: you press a key and it reads what's on screen. | $0 |
| **Your own trades** | **Yes.** What you paid and what you sold for, typed or recorded when you mark an item sold. | $0 |

Recommendation:
- **Build on your own observations first.** They're free, allowed, and get better the more you
  check prices.
- **Separately, email MeowDB for API permission.** A yes gives history from day one.
- Look at mesos.watch only if NX items are covered and the price is worth it.

## meso.watch public API: free, allowed, covers NX (Dec 30)
Jason pasted meso.watch's Terms of Use (updated Dec 25, 2026). They replace the handoff's "no
scraping / ask permission" note for **API use**.
- **Allowed without asking:** personal tools, Discord bots, fan sites and AI assistants may use
  `GET https://meso.watch/api/v1/search?q=…&locale=en` and `/api/v1/item/:slug`, or the MCP
  server at `https://meso.watch/mcp`.
  - No key needed: send a descriptive User-Agent.
  - Data is **4-hour delayed aggregates**.
  - Limit: **60 requests a minute per IP**.
- **Rules:**
  - Cache responses for 1–4 hours.
  - Look items up on demand: no bulk crawling or mirroring.
  - **Credit MesoWatch with a link to https://meso.watch/item/:slug wherever prices are shown.**
- **Off limits:** live listings, seller names, raw sales, `/data/*`, and scraping the site's
  pages.
- **Needs written permission** (contact@meso.watch or u/MesoDotWatch): storing price data "piece
  by piece over time", or building a database from it. So the app must **not** keep its own
  long-term price history from meso.watch without their written OK.
- **Checked Dec 30** (2 searches, UA "MapleInventory/0.1"):
  - Dark Seraphim: typical 2.0m, low 1.6m, high 2.7m, trend7d −22%, liquidity high.
  - Christmas Padded Jacket: typical 95k, low 78.7k, high 108k, trend7d 0%, liquidity high.
  - Both are category "Cash Shop". **NX items are covered.**
- **What this gives the app now, for free:**
  - estimated value per item and per category;
  - where the price sits in its low–high range;
  - the 7-day trend and liquidity;
  - first sell / hold / buy hints.
- **Longer trends** (peaks across weeks, box lifecycle) need either meso.watch's written
  permission to keep a daily snapshot of owned items, or a source whose terms allow storing.

### Jason's decision on keeping a log (Dec 30)
Jason reads the "cache 1–4 hours" line as best practice: cache results and don't call the API
again within 1–4 hours. He doesn't read it as a limit on keeping what was looked up. So the app
keeps a **running log of its own lookups**, within these limits:
- **Only on-demand lookups of items Jason owns** (or opens by hand). No crawling, no lists of
  items he doesn't hold, nothing that rebuilds their database.
- **At most one API call per item per 4 hours.** At most one stored snapshot per item per day.
  Calls are spaced well under 60 a minute.
- **The log stays on his PC.** It is never shared, exported or pooled with friends, because
  republishing or redistributing is banned. Friend pooling uses only players' own numbers (F9
  reads, trades).
- Every price shown links to `https://meso.watch/item/:slug`. A "Prices from MesoWatch" credit
  sits wherever its numbers appear.
- Log rows are tagged `source = meso.watch`. One button deletes all of them, in case
  MesoWatch's terms change or they ask.
- Nothing else in their terms changes: no site scraping, no live listings, no `/data/*`.

## Other price sources (no bots, Dec 30)
Price sites mostly run bot scanners or collect scans from players. We won't copy that. These
sources stay within the rules:
1. **F9 screen read of the Free Market / Owl results you're already looking at.** One key press
   reads one screen. It never pages through results or sends input, because that would make it
   a bot.
2. **Your own buys and sells**, logged when you mark an item sold or bought. These are the most
   reliable prices: real trades, not asking prices.
3. **Friends' reads, pooled.** If friends use the app, each person's F9 reads and sales go into
   a shared file (for example, a private GitHub repo or CSV), with their consent. That's a small
   group of players sharing what they see for themselves. Free.
4. **MeowDB / meso.watch, with permission.** One email each; free if they say yes.
5. **Typed prices** from trading chats or price threads. Typed only: scraping Discord breaks its
   terms.
6. **mesos.watch API** (paid). From Jason's screenshot of the plans page (Dec 30):
   - **Merchant:** API "1,000 requests a day": "Tokens for your own scripts and tools: your
     alerts, and item prices and listings as JSON."
   - **Tycoon:** 5,000 requests a day, plus **sales history and the live listings feed**
     ("Tycoon only").
   - This corrects the handoff, which said Merchant included 90 days of sales history.
   - Merchant costs Jason about $10 a month more than his current plan.
   - With Merchant only, the app builds its **own** history by saving current prices once or
     twice a day per owned item (a few hundred requests at most).
   - Still to check: whether NX / Deco items have prices there.
   - meso.watch (a different site) also blocks automated reading (403 on /terms, Dec 30).
     Permission has to be asked by hand.

## Phase 1: Inventory health (no market data needed). Suggested next build.
"Not losing value" is mostly about **seeing** where value sits idle or leaks:
1. **Sort and group in the app:**
   - Sort by value, by days held, by price paid, or by profit/loss.
   - Group by item, with copies counted.
   - Filters: "unpriced", "stale price", "duplicates", "untradeable".
2. **Value at risk list.** Each row says why the item is flagged:
   - **Duplicates:** extra copies sitting idle.
   - **No value recorded:** you can't tell if it's worth keeping.
   - **Stale value:** not checked for N days.
   - **Untradeable but valuable:** an item coloured or equipped by mistake. Nothing can be done
     about that one, but the list shows it so it isn't repeated.
   - **Held a long time with no plan.**
3. **Portfolio summary:**
   - Total cost (NX / $) versus estimated value (mesos).
   - Top holdings, and how much of the value sits in one item.
   - Slots used out of capacity (slots have a cost too).
4. **Per-item plan field:** "hold", "sell above X", or "stamp / junk". It ties in with the
   existing junk-sell-vs-Aurora-stamp analysis.

"Inventory sorting" could mean the sorting in point 1, or a suggested in-game layout (for example,
sell candidates first). **Question 1** below asks which.

## Phase 2: Price log (your own data)
- **A new `prices` table:** item, time, price, number of listings, source
  (owl-scan / typed / own sale / MeowDB).
- **Owl scan hotkey (F9):** with the Free Market search results open, press F9. The app reads the
  listed prices for that item from the screen and saves the lowest, the median and the listing
  count. It follows the same rules as now: screen pixels only, only while the game is in front,
  no input sent.
- **Your sales:** marking an item sold asks for the sale price, so the app learns real prices.

## Phase 3: Signals (sell / hold / buy)
These are guidance from the data, not predictions. With a few points a week they stay simple and
explainable:
- **Where the price sits:** the current price against its 7- and 30-day range. Top 20% = "sell
  zone"; bottom 20% = "buy zone".
- **Trend:** the slope of the last 7 days, and whether it's flattening after a rise, which is a
  typical moment to sell.
- **Liquidity:** listings rising while the price falls means sellers are piling in, so wait or
  sell early. Few listings means a thin market, so expect big swings.
- **NX item lifecycle**, the most useful model for real-money NX. New box items usually go:
  launch spike (hour 1) → decay to a floor → **rebound when the item leaves the shop/box**.
  - A small **event calendar** you fill in (box release and end dates) lets the app say things
    like "released 3 days ago, still above its usual floor: sell window closing" or "left the
    shop 2 weeks ago, rebounding".
- **Back-test:** once data builds up, check how past signals would have done before trusting new
  ones.
- **Shown as:** an "Action" column (Sell zone / Hold / Watch / Buy zone), a reason ("top 15% of
  30-day range, trend flattening"), and a small price chart per item.

## Assumptions and constraints
- Pixels only. Never game memory, files, input or automation (unchanged).
- No reading of maplestory.watch or meso.watch. MeowDB only with written permission.
- Meso prices only. The app records what NX/$ you spent so you can see profit, but it does
  **not** help trade mesos for real money (that's against Nexon's terms).
- Signals are not financial advice. Real money is involved, so every suggestion shows its reason
  and its data.

## Cost
- Phases 1–3 on your own data: $0.
- MeowDB API: free if they grant it (costs you an email).
- mesos.watch: paid, price not checked. Only if wanted.

## Built Dec 30: Phase 1 + categories + MesoWatch values
- **inventory_db:**
  - New item columns: `category`, `tags`, `sold_price`, `sold_at`. Older databases gain them
    automatically.
  - New tables: `price_lookups` and `prices`.
  - New functions: `set_category`, `mark_sold`.
  - Price paid accepts typed shorthand like "2.5m" or "95k".
- **portfolio.py:**
  - Categories: flip, pure, investment, keep.
  - `suggest_category` (from Source and Price paid).
  - Cost, value and profit (realised / unrealised); pure items cost 0.
  - `risk_flags`: copies, falling 7-day trend ≤ −15%, no market price, old price, price paid
    missing, no category, held 60+ days.
  - `category_totals`, `parse_mesos`, `short_mesos`.
- **market.py:** MesoWatch public API.
  - Searches by name and needs an exact match. Gendered (M)/(F) names are searched without the
    suffix.
  - 4-hour cache per item, at least 1.5 s between calls, one snapshot per item per day.
  - Failed lookups aren't stored, so they're retried next time.
  - `signal`: sell zone / buy zone once 7 days are logged. Before that it only shows the trend.
  - `delete_all`.
- **app.py:**
  - New columns: Category (shows "suggest: …" in italics until one is set), Value, Trend 7d,
    Signal, Profit, Days held, Flags, Tags.
  - New filters: category and "Value at risk only".
  - Category menu works in grouped view too, and includes "Use suggestions".
  - "Update prices" button, plus checks at start-up and every 30 minutes. Each item is still
    looked up at most every 4 hours.
  - Mark sold asks for the sale price.
  - A totals line per category, and a "market value" chip.
  - MesoWatch credit link; double-clicking a price opens its meso.watch page.
  - Settings: a toggle for market prices and a "Delete stored prices…" button.
  - `NumberCell`, the app's only class: Qt sorts table cells by their text and drops thousands
    separators from numbers, so this cell shows commas and sorts by value.
- **Tests:**
  - test_market.py (new, offline, 48 checks): ALL OK.
  - test_scan: 0 wrong, 0 problems. test_names: ALL OK.
  - Offscreen UI check with fake prices and temp files only (suggestions, grouped category,
    risk filter, sold with price, double-click link, delete prices): passed.

## Built Dec 30 (later): mesos.watch as the main source, plus Type, Season and Action
- **Jason upgraded to mesos.watch Merchant.**
  - API: `https://api.mesos.watch/v1/prices?ids=…` (batched) and `/v1/items/<id>/listings`.
  - Auth: Bearer token.
  - Limits: 60 a minute per token, 1,000 market calls a day per account. Remaining calls come
    in the headers (`X-RateLimit-Daily-Remaining`).
- **What /prices returns per item:** typical (30 days), sales_30d, listings, stores, channels,
  cheapest_unit plus where (channel, room, owner), newest_seen_at. World: windia.
- **Listings return:** unit price, channel, room, owner, shop title, listed_at, and more.
- **Token:** saved with Windows DPAPI in `mesos_token.bin` (gitignored) via `secret_store.py`,
  and entered in Scan & settings. The token Jason shared in chat on Dec 30 should be revoked
  and replaced.
- **market.py:**
  - `fetch_mesos`: 50 ids per call, at most one call every 15 min.
  - `listings`: shown only, never stored.
  - `check_token`.
  - `latest()` prefers mesos.watch and fills in the 7-day trend, range and link from
    meso.watch. `premium` = cheapest ask vs 30-day typical.
  - Seller names and locations are never stored.
- **portfolio.py:**
  - `slot_type` from the game id prefix. Matches MesoWatch's `cashSlot` (Overall checked).
  - `season_of`: a tag wins, otherwise a guess from the name.
  - `season_ending`: warns from 21 days before to 10 days after; winter ends Jan 10.
  - `action`: Sell now (hot ≥ +25% or season ending, and sells easily: 30+ sales in 30 days
    or liquidity high), Sell spare, Watch (≤ −15%), Hold, Keep.
- **app.py:**
  - New columns: Type, Lowest ask, Trend (vs 30d, or 7d), Action (with reasons in the
    tooltip; Sell / Buy zone once 7 days are logged), Season.
  - Listings window.
  - Token box (Save checks the token first), plus the option "Also use MesoWatch".
- **Tests:** test_market ALL OK (now also batching, token errors, source preference, listings,
  type, season, action); test_scan 0 wrong, 0 problems; test_names ALL OK. Offscreen UI
  check passed.
- **Still unknown:** mesos.watch's terms on storing data. Jason to paste them. Until then the
  app follows the same limits as for MesoWatch: owned items only, one daily snapshot, kept
  locally, deletable.

## Built Dec 30 (evening): sell helper, buy watchlist, box value, value over time
Jason chose 1, 3, 4 and 6. Price alerts were skipped because mesos.watch already alerts via
Discord.
- **tracker.py (new):**
  - Watchlist CRUD, and `deal`: cheapest ask ≤ target, or ≥ 15% under the 30-day typical.
  - Boxes: `chances` (typed %, the rest shared equally, scaled if over 100%), `box_value`
    (expected value, range, chance one box beats its cost, missing prices noted).
  - `record_value` / `value_series`: one inventory-value row per day.
  - `item_series`: mesos.watch preferred per day.
  - `undercut`, `supply_hours` (listings ÷ sales per hour), `sell_advice`.
- **Tables:** watchlist, boxes, box_items, value_history.
- **Price refresh:** prices owned + watchlist + box items in the same batched mesos.watch call.
  After each refresh it records the day's value and announces new deals (status line, scan
  log, "deal" chime).
- **app.py:**
  - Inventory gets List at and Supply columns. The Listings window shows sell advice.
  - New tabs:
    - **Watchlist:** add by name with autocomplete, optional target, deal highlight,
      cheapest-at channel and room (held in memory from the latest call, never stored).
    - **Boxes:** new or delete box, cost, items with optional chance, expected value.
    - **Value:** total-value line chart with a day table, plus a per-item chart (typical +
      lowest ask) with its table.
- **charts.py (new):** QtCharts, styled per the dataviz skill.
  - Palette validated: blue #338ced and orange #e76624 on #1c1f27 pass every check.
  - One axis, 2px lines, 8px markers with a surface ring, hairline grid.
  - Legend plus end labels for 2 lines; hover tooltips.
  - Axis labels in k/m.
- **Tests:** test_market ALL OK (+19 tracker checks); test_scan 0 wrong, 0 problems;
  test_names ALL OK. Offscreen check of all three tabs (made-up data, temp files) passed,
  screenshots reviewed.

## One-month mesos.watch trial (started Dec 30)
- Decide at the end of January. Track:
  - calls used a day (shown after each update);
  - whether "Sell now" was right;
  - watchlist deals bought and their profit.

## Next Session Start Here
1. **mesos.watch:** Jason reads https://mesos.watch/plans, /api and /terms in his browser, or
   pastes them here. Decide only once these are known:
   - the monthly $ price;
   - whether NX / cash / Deco items are covered;
   - whether a personal desktop app may call the API and cache results;
   - whether friends would each need their own key.
2. **Done Dec 30** (see "Built Dec 30" above). Next: Jason's live check. Do the real lookups find
   his items, do the suggested categories make sense, and is the value-at-risk list useful?
   Originally planned: Phase 1 with the v2 categories:
   - a category field plus suggestions;
   - category filter and totals;
   - sorting by value / days held / profit;
   - the value-at-risk list.
3. **Then:** Phase 2 price log. The table is designed so any source fits: mesos.watch API, F9 Owl
   scan, typed prices, own sales.
4. **Then:** Phase 3 signals.
- Before building the F9 Owl scan, Jason saves 3–4 screenshots of Free Market / Owl search
  results (different items, page counts) to `recordings\`.
