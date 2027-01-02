# Model plan v1: predicting price moves for investments and swing trades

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

## Open question: more history from Cozy
Cozy's history call gives 30 days of daily prices per item. MIMS fetches it only for owned
items. A one-time fetch for, say, the 200-300 items that sell most would give Phase 1 about 30
days × 300 items right away, instead of waiting weeks. That is 300 calls at under 60 a minute
(about 5-10 minutes), then one refresh a day. Cozy's rules ask clients to "go easy". This
needs your OK, and ideally a quick check with Cozy that a one-time pull of this size is fine.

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
- Get the user's OK on Phase 0 (collector + crate timeline + Events list) and an answer on
  the Cozy history pull.
- Before building the collector, check it fetches only the usual-prices file, at most once
  per 6-hour file, with the same key storage (cozy_key.bin), and writes to `cozy_snapshots`
  through the existing `cozy.save_snapshot`.
- Other open items: Mark sold "listed at / listed on"; Cozy vs mesos.watch check ~Jan 7;
  mesos.watch plan decision at the end of January.
