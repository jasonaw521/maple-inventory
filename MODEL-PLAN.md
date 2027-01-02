# Model plan v3: predicting price moves for investments and swing trades

Written Jan 1, 2027. This replaces "Part C" of PRICING-PLAN.md and goes further: it covers every item Cozy
prices, not just the ones you own, so it can suggest things to buy.

## The short version
- **Not enough data yet to trust a model.** MIMS has 2 days of its own price log, 4 Cozy
  snapshots, and 30 days of daily Cozy history for 28 owned items. A model trained on that
  would mostly learn December's holiday swings.
- **The data that will matter is already being collected**, but only while MIMS is open. Cozy
  publishes a new price file for all ~1,840 items every 6 hours. MIMS saved 4 of the 8 so far.
  Step one is to stop missing them.
- **The realistic path:** fix data collection this week, build the backtest and simple
  baselines in mid-January, and train and judge the model in late January when there are about
  4 weeks of data. The model goes into the app only if it beats the simple rules after fees.

## What the model predicts
1. **Swing trade / investment signal (main target).** Each item's price change over the next 7
   days, taken from Cozy's usual price. Also the chance it rises or falls more than 10%.
   A 3-day version is tested for short swings.
2. **Time to sell (later).** For a listing at the lowest, top 3 or top 5, how long until it
   sells. This needs real sales marked with where they were listed. There are 0 so far, so
   mark sales as you make them.

**Fees set the bar.** A round trip costs the 3% shop fee (5% for a trade) plus the gap between
buying at the lowest ask and selling under the next one. A move under about 8-10% isn't worth
trading, so the model is judged on whether it finds the moves above that bar.

## Inputs (features)
From Cozy snapshots, for every item:
- **Price trends:** change over 1, 3, 7 and 14 days; how bumpy the price is (volatility);
  where the price sits in its 7-day low-high range.
- **Supply and demand:** the number of listings and how it changed; sales per week and how
  that changed; whether Cozy's price is "sold" or only "listed" (sold prices are firmer).
- **Item:** price level, slot type (hat, overall, weapon cover...), untradeable or tradeable.

From Nexon's news feed (already collected):
- **Crate life cycle.** This is the main idea to test. Crate items usually fall while a crate
  is on sale (new supply every day) and firm up after it leaves the Cash Shop. Inputs are days
  since the item's crate came out, whether it is still sold, the item's drop rate (rare =
  scarcer), and how many crates contain it.
- Days to or since holidays and events; the Events list (still to build) adds manual entries
  such as patch notes, maintenance and double-drop weekends.

From mesos.watch (owned and watchlist items only):
- The lowest ask against worth, and the shape of the listings (gap between the lowest and the
  5th lowest, how many listings are fresh).

## Method
- **Baselines first:** "always hold", momentum (up stays up), mean reversion (up comes back),
  and the current rules v2. The model must beat all four.
- **Models, simple first:** a ridge regression, whose reasons are easy to read, then
  gradient-boosted trees (scikit-learn's HistGradientBoosting). Both are free.
- **Walk-forward backtest:** train on weeks 1-3, test on week 4, then slide forward a week.
  The model never sees the future.
- **Scored on:**
  - ranking (do the top-ranked items really rise most?);
  - hit rate on moves over 10%;
  - simulated profit after the 3% fee and the bid-ask gap, buying only items that sell at
    least 7 a week.
- **Guardrails:** skip items with under 7 sales a week, never count untradeable items as buys,
  and cap any single bet at a share of the inventory.

## How it shows in MIMS (once it passes)
- **Forecast column:** expected 7-day change, with the top 3 reasons on hover (for example
  "crate left the Cash Shop 12 days ago; listings down 30% this week").
- **Model Action next to the rule's Action.** The rule stays in charge until the model has won
  the backtest and matches your real sales for a few weeks.
- **New "Opportunities" tab:** the top predicted rises among items you don't own, filtered to
  ones that sell, with the price to buy under and the expected profit after fees.

## Phases
| Phase | When | What |
|---|---|---|
| 0. Data | This week | A small background collector saves each 6-hourly Cozy file even when MIMS is closed (Windows Task Scheduler, 4 calls a day). A crate-timeline table from the news feed. The Events list. |
| 1. Backtest bench | ~Jan 10-14 | `model/` scripts that build the feature table from the saved data and score the baselines. The first numbers will be weak. |
| 2. Model | ~Jan 28+ (4 weeks of data) | Ridge and trees, walk-forward, a report file. Go or no-go for the app. |
| 3. In the app | After a "go" | Forecast column, model Action, Opportunities tab. Retrain weekly, offline. |
| 4. Time to sell | Once ~30 sales are marked | Model for when listings at each rung sell. It replaces the fixed playbook only if better. |

## Built Jan 1-2 (v2)
- **News as it drops** (`news.py`): the index is checked hourly. Every Classic post (patch
  notes, events, maintenance, Cash Shop) is stored. Each post is read once for the item names
  it mentions (only multi-word names outside Cash Shop posts, because one-word names such as
  "Orange" match ordinary words). Crate sale start and end dates are kept. The app has a News
  tab.
- **Collector** (`collector.py`): Windows scheduled task "MIMS collector" runs hourly and at
  log-on, without admin rights, with MIMS open or closed. It handles Cozy files, news,
  histories and the model (daily). Remove it with `Unregister-ScheduledTask 'MIMS collector'`.
- **History pull done:** 300 items x 30 days (9,000 daily prices), at 20 then 30 calls a
  minute, no errors. Items that later join the busiest list get their history once.
- **Model bench** (`model/`) and its first real run (320 items, 31 days, Dec 3 - Jan 2):

| Horizon | Best model (rank corr) | Momentum | Reversion | Best trade after fees |
|---|---|---|---|---|
| 3 days | trees 0.19 | 0.20 | -0.20 | momentum -5.1%, trees -4.7% |
| 7 days | trees 0.11 | 0.23 | -0.23 | momentum -4.3% |

  So far, momentum (what rose keeps rising) is the signal to beat. Nothing makes money after
  fees yet: December was a falling, post-holiday market with only 30 days of data.
- **News check (first look, small samples):**
  - Items whose crate just left the Cash Shop rose about 6% over the next 1-3 days (30
    item-events).
  - After patch / update posts, busy items rose about 5.5% over 1-3 days and gave it back
    by day 7.
  - These are the short-swing patterns to confirm as more events arrive.
- **Market tab:** the 300 items with the most mesos traded a week (price x sales; sorting by
  sales count gave potions). Shows 1/3/7-day moves, forecasts with reasons, crate state,
  news, owned, a swing-candidate filter, and Watch selected.

## Decision Jan 2: no 1-day swings
The user's view: swing trades work over **3 days, 7 days and 2 weeks**, mostly around update
news as it happens, not 1-day moves. So:
- the model forecasts 3, 7 and 14 days ahead, and the 1-day change is no longer an input;
- the Market tab shows 3d / 7d / 14d moves and forecasts (no 1d);
- the news check measures moves 3, 7 and 14 days after each event;
- **swing candidate** = named in patch notes or event news in the last 7 days, or a 3/7/14-day
  forecast of 8%+, but only for a horizon that has passed its backtest (GO). Until then it is
  news-driven only (with no patch since Dec 8, nothing is flagged on Jan 2).

First run with 14 days (Jan 2): 3-day and 7-day as before (momentum 0.20 / 0.23 leads); 14-day
has only 3 test days. After update posts, busy items rose about 6% over 3 days and fell about
4% by day 14: buy on the news, sell within days, not weeks, is the pattern to confirm.

## Expanded universe (Jan 2)
- **Followed items:** the top 500 by mesos traded a week (97% of all mesos traded) plus every
  NX item that sells 10+ a week: 700 items. Both the collector and the Market tab use
  `screener.universe`.
- **Histories:** 504 more fetched by the scheduled task itself (its first run, 12:18 AM, 30 a
  minute, no errors). 804 items now have 30 days of history. The model has an "is NX" input,
  and the Market tab has an NX-only filter.

### What the history says about NX swings (802 items, Dec 3 - Jan 2)
Fees: 3% shop fee + 2% buy-sell gap.

| NX items, hold | Beat the fees | Median after fees | Made 10%+ after fees |
|---|---|---|---|
| 3 days | 33% | -5% (price flat) | 14% |
| 7 days | 41% | -4% | 26% |
| 14 days | 50% | 0% | 34% |

- The user's read is partly right. A quarter to a third of NX 7-14 day holds cleared the fees
  by 10%+, far more than non-NX items (12-17%). The median NX item didn't move, though, so the
  money is in picking, not holding everything.
- Buying NX items that already rose 5%+ did not beat holding. Over these 30 days the move was
  usually over by the time it showed.
- Around update posts, followed items were up about 13% after 3 days, 12% after 7 and 9% after
  14 (684 item-events). This is mostly the Dec 8 patch plus the holiday season, so it is one
  event, not yet a rule. The next patches will tell.
- Models scored on NX only: no edge yet at 3 or 7 days. The 14-day numbers look good
  (momentum +13.6% after fees) but rest on 3 test days.

## Proposal Jan 2 (v3): more history, more patch info, wider coverage (A, B, C built; F scoped)

### What limits the model
- **Days of prices, and the number of patches in them.** Item count matters less. 700 items
  moving on the same Dec 8 patch are one event, not 700. Only a new patch adds an event.
- **Price history can't go back further than 30 days with the sources we're allowed to use.**
  - Cozy's `/items/{id}` returns the last 30 days, and that's the only history it offers.
  - The collector now saves the whole Cozy usual-prices file (about 1,830 items) every 6 hours.
  - So the history grows by a day every day for every item, whether it's followed or not. The
    30-day window only limits the backfill.
- **Old patch notes have no prices from that time to pair with.** The feed holds 58 Classic
  posts from May 2025 on, including 4 update posts. Only posts from Dec 3 on line up with a
  price.

### Options (cost, limits, what it buys)
| # | Option | Calls / cost | Within the rules? | Adds |
|---|---|---|---|---|
| A | Backfill 30-day history for all Cozy items (~1,020 more) | ~1,020 calls once, ~35 min at 30/min; run by the scheduled task | Yes: under 60/min, one time | Full coverage. Low-volume items give noisy prices, so trading signals stay on items with 10+ sales a week. The rest feed market-wide inputs. |
| B | Read all 58 Nexon posts once (drop the 90-day limit for one run) | ~20 more posts, 2 s apart, ~1 min | Yes: each post read once | Crate and sale calendar back to May 2025: how often each crate returns and how long it stays off sale. Adds crate inputs, not price events. |
| C | New inputs from data we already save: market-wide trend, the item's category trend, "days since this crate last sold", listings up or down before a move | 0 calls | Yes | A different angle, not more data. The main fix if the Jan 28 verdict is no-go. |
| D | Ask Cozy by email whether longer history exists (e.g. since launch) for personal use | free; you send it | Yes, by asking | Could mean months of data at once: the single biggest gain, if they say yes. |
| E | Ask MeowDB by email (contact@meowdb.com) for API permission | free; you send it | Only with a yes | Long price history, if they allow it. |
| F | Log mesos.watch (Merchant API) lowest asks daily for the ~300 busiest NX items | ~300 of your 1,000 calls a day; you already pay for the plan | Yes: Merchant API with your token | A second price source and real asks next to Cozy's estimate. Doesn't extend history back. |
| G | mesos.watch Tycoon (sales history, 5,000 calls a day) | **paid**: costs more than Merchant (the price wasn't on the Dec 30 screenshot) | Yes, if bought | Real sales history. Depth unknown; check before paying. |

### Recommendation
- Do **A, B and C** now. They're free, inside every limit, and about a session's work.
- Send the emails for **D** (and **E** if you want it). I can draft both for you to send.
- Hold off on **F** until the Jan 7 Cozy vs mesos.watch check.
- Hold off on **G** until a free model is close to GO.
- Coverage ceiling: the items Cozy prices (about 1,830). After A, every one has data.
  Items outside Cozy have no allowed data source.

## Built Jan 2 (v3: A, B, C)
- **A. Every Cozy item gets its history.** The collector fetches the followed items first,
  then every other item Cozy prices, most sales first (`collector.history_order`,
  `BACKFILL_ALL`).
  - Still 30 calls a minute.
  - The ~1,020 missing items are a one-time catch-up of about 35 minutes. The scheduled task
    does it on its next run.
  - Items Cozy adds later get their history once.
- **B. All Classic posts read once.** `news.READ_DAYS` is now 730, back to the feed's first
  Classic post in May 2025.
  - 24 older posts were unread (18 general, 5 maintenance, 1 Cash Shop), about a minute at
    2 s apart.
  - This fills in the crate calendar.
- **C. New inputs** (`model/features.py`):
  - listings change over 3 days;
  - how many times the item's crate has been sold before;
  - the whole market's 3- and 7-day change (median over every priced item that day);
  - the item type's 7-day change (median over 5+ items of the same type).
- **Trade on what trades.** The model trains, backtests and forecasts only on the followed
  items (`train.tradeable_ids`: top 500 plus active NX). Thin items feed only the
  whole-market and item-type inputs. The report says how many items fed those inputs.
- **First run** (temp copy of the DB, before the backfill): 698 tradeable items, 31 days, still
  no GO.
  - At 3 days, momentum's rank correlation is 0.108 against 0.090 for the trees.
  - At 7 days, it's 0.093 against 0.073; every trade loses after fees.
  - More days and the next patch are what's missing.

## Scope: F. Use more of the mesos.watch Merchant plan (not built yet)
**Why it's cheap:** the prices call takes 50 game item ids at a time (`market.BATCH`).
- All 700 followed items: 14 calls.
- All ~1,830 Cozy items: 37 calls.
- The plan allows 1,000 calls a day.
- MIMS uses 1 call per 15 minutes while it's open: at most 96 a day, since all owned items fit
  in one call.
- So most of the plan sits unused today.

**What each call gives** (per item): the 30-day typical price, 30-day sales, live listing
count, cheapest ask, shop count, and when it was last seen. It gives no sales history; that
is Tycoon only.

**Proposal:**
| Choice | Calls a day | Share of the 1,000 |
|---|---|---|
| Followed 700, every hour | 336 | 34% (plus up to 96 for MIMS = 43%) |
| All ~1,830, every 2 hours | 444 | 44% (plus MIMS = 54%) |
| Followed 700 hourly + all every 6 h | 336 + 148 = 484 | 48% (plus MIMS = 58%) |

- **Recommended:** the followed 700 every hour, plus all items every 6 hours.
- **Reserve:** the collector stops early if `X-RateLimit-Daily-Remaining` drops below 300, so
  MIMS always has calls left.
- **Where it goes:** a new table `mesos_snapshots(made_at, game_id, typical, sales_30d,
  listings, cheapest, stores)`.
  - About 17,000 rows a day.
  - Hourly rows kept 14 days, then the last of each day.
  - Local only, like everything else. Seller names and listings are never stored (unchanged).
- **Game ids** come from the Cozy snapshot. Items without one are skipped.
- **What it adds to the model and the Market tab:**
  1. **Hourly reaction to news:** the news index is checked hourly too. After patch notes
     drop, MIMS sees which items start moving within hours, not the next Cozy file (up to
     6 h) or the next day. This is the swing entry point.
  2. **Real asks next to Cozy's estimate:** the gap between the cheapest ask and the typical
     price, and listings piling up or thinning, as model inputs.
  3. **A cross-check for Cozy:** the Jan 7 comparison becomes a running one.
- **Work:** about one session.
  - A `mesos_collect` step in the collector (reusing `market.fetch_mesos`) and the new table.
  - Three or four inputs, tests, and a "live ask / listings 24h" pair of columns on the
    Market tab.
- **Cost:** no extra money; it uses the plan you already pay for.
- **To settle first:**
  1. **NX coverage.** How many of the 700 have a mesos.watch price? Check with one 14-call
     pass before building.
  2. **The plan's wording:** "Tokens for your own scripts and tools: your alerts, and item
     prices and listings as JSON." A personal, local price log fits that. If their terms
     say otherwise, follow them.
  3. **Whether you keep Merchant** past January. This scope is the case for keeping it.

## Assumptions
- Cozy's usual price is a fair picture of the market, and its 6-hour files keep coming.
- Crate releases and removals drive NX cosmetic prices (to be tested, not assumed in the app).
- The future resembles the past: a market-wide shock (patch, wipe, ban wave) breaks any model.
  The backtest shows how wrong it is; it gives no guarantees.

## Constraints
- Windows, Python 3.14, PowerShell. Everything runs locally and offline after collection.
- Data rules stay as they are:
  - Cozy: your key, gentle call rate, no sharing of the data set;
  - mesos.watch: Merchant API only;
  - Nexon's feed: once a day.
  - No scraping of MeowDB, maplestory.watch or Snail Street.
- The model files and the data stay off GitHub; the repo is public, and Cozy's data may not
  be republished. Code only goes in the repo.

## Cost
- **Free:** scikit-learn and numpy (not installed yet: `pip install scikit-learn`, about
  50 MB), Windows Task Scheduler.
- **API calls:** Cozy adds 4 calls a day for the collector (plus the optional history pull).
  mesos.watch is unchanged.
- **Time:** about a session each for phases 0, 1 and 3, and one or two for phase 2.

## Next Session Start Here
- Check `collector.log` after the next hourly run: histories about 1,020 (the backfill), news read about 24.
- F (mesos.watch hourly log) is scoped above: first a 14-call NX coverage check, then build on your OK.
- D / E emails (Cozy longer history, MeowDB permission) are still yours to decide.
- Check `collector.log` has hourly lines (and the 6-hourly "usual: new"), and
  `model/out/report.md` is refreshed daily.
- When the next Classic patch notes drop, check the Market tab's swing candidates and the
  report's "update post" row: does the +3 to +7 day rise repeat?
- Around Jan 7: Cozy vs mesos.watch 7-day check.
- Around Jan 28 (~8 weeks of prices): the first fair GO / no-go. If still no-go, try:
  - classification (will it clear 10% after fees?) instead of the raw change;
  - NX-only models;
  - a market-wide trend input;
  - news-window features (days to / since patch notes that name the item).
- Other open items: Mark sold "listed at / listed on" (no sales yet); mesos.watch plan at the
  end of January.
