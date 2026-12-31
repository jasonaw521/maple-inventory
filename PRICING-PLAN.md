# Pricing plan v1: which number comes from where, then a model for actions

Status: **proposal, waiting for the user's OK** (Dec 31, 2026). Revised the same day: **no
seasons** (see below).

## No seasons (the user's call, Dec 31)
With palette recolours, holiday-themed items are reused all year: Santa Girl Overall sells
because it is the only short monotone dress, not because it's Christmas. So no rule, warning or
column guesses a "season" from an item's name. Removed from the app on Dec 31 (Season column,
"season ends soon" Sell now, the List high season warning). If the calendar matters, the
model learns it from the data.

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
5. **Action rules v2** (interim, until the model is ready), all explained in the tooltip:
   - **Sell now:** sells easily, asks are well above worth (vs worth >= +10%) and the 7d trend
     is up.
   - **Watch:** 7d trend <= -10% (falling).
   - **Hold:** everything else (several copies are fine, as decided Dec 30).
   - **Buy zone** (watchlist only): lowest ask <= worth -15% and not falling.
   Thresholds are first guesses. Part B's data tunes them; Part C replaces them.

## Part B: collect the data a model needs (start with Part A, runs by itself)
- **Whole-market snapshots:** each time Cozy publishes (every 6 h), save every item's usual,
  basis, window, weekly sales and listings to a local table (`cozy_snapshots`). That is one
  request we already make, and it builds history for all 1,815 items, not just owned ones.
  Local only, never shared (Cozy's rules allow a local copy, not redistribution).
- **Daily per owned / watched item** (`value_checks`, extended): Cozy 7-day, change_7d, usual,
  mesos.watch cheapest, listing count, 30-day sales, the mesos.watch 7-day (from Jan 7), the
  Action shown that day.
- **Outcomes:** Mark sold already stores the sale price and date. Add "listed at" and "listed
  on" (optional) so time-to-sell can be learned.
- **News and events (by hand):** a small Events list (date, type such as event start or end,
  cash-shop rotation or patch, and the items or tags it touches). Typed or pasted by you;
  never scraped.

## Part C: the model (once about 4 weeks of data exist, around late January)
- **What it predicts:** each item's change in worth over the next 7 days (and the chance it
  drops more than 10%). Actions follow from that: a predicted drop means Sell now, a rise
  means Hold, and for the watchlist a dip that should recover means Buy.
- **Inputs:** 1d / 7d / 30d trend, vs worth, supply, weekly sales, listings change, item type,
  day of week / month, events in the window, and the gap between Cozy and mesos.watch. No
  hand-made seasons; a recurring calendar effect has to show up in the data to count.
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

## Decisions for the user
1. Go ahead with Part A as written (columns, Cozy trend, vs worth, rules v2)?
2. Start Part B's whole-market snapshots now (local only)?
3. Anything in rules v2 to change before it ships (10% / 15% thresholds, Buy zone on the
   watchlist)?

## Next Session Start Here
- If approved: build Part A in app.py / portfolio.py (Action rules v2 in `portfolio.action`,
  trend from `cozy` history), then the `cozy_snapshots` table in cozy.py / inventory_db.py.
- Tests: test_market (rules v2), test_cozy (1d / 7d change, snapshots). Offscreen render check.
- Around Jan 7: first Cozy vs mesos.watch 7-day comparison from `value_checks`.
- Late January: Part C backtest; the mesos.watch plan decision.
