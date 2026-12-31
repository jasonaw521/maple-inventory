# Price source comparison: Cozy Markets vs mesos.watch (plan v1, Dec 30, 2026)

**Goal:** find out which source matches what the game shows right now, so the app (and the
end-of-January mesos.watch decision) rests on evidence. Measure three things: how
**accurate** each source is, how **fresh** it is, and whether its **trends** move with the
real market.

**Status:** plan only. It needs (1) a Cozy Markets API key (applied Dec 30, reviewed by hand)
and (2) approval of this plan. Nothing is built yet.

## The yardstick: what the game shows

A source can only be judged against something real. There are three kinds of real
observation, from cheapest to richest:

| Observation | How it is captured | What it tests |
|---|---|---|
| **Spot check** | In the Free Market, look up an item, then type in the app the lowest price seen (and how many shops list it). One dialog, about 10 seconds. | Lowest ask: accuracy and freshness |
| **Own trade** | Already recorded: *Mark sold* (sale price) and *Price paid*. | Typical / usual price vs real deals |
| **Shop reading** (later, optional) | Read prices from a Free Market shop window on screen, the same pixels-only way as the inventory scan. | Same as spot checks, with no typing |

Shop reading is a separate project (new screen layout, new reader tests). Start with spot
checks; build shop reading only if typing becomes the bottleneck.

## What is compared (like with like)

| In-game observation | mesos.watch field | Cozy field (to confirm from their docs) |
|---|---|---|
| Lowest price in the FM now | `cheapest_unit` (+ `newest_seen_at`) | lowest / current listing price, if offered |
| What it actually sells for | `typical` (30-day, from sales) | "usual price" |
| How many shops list it | `listings` | listing count, if offered |
| Data age | `generated_at`, `cheapest_where.seen_at` | update time / `next_update_at` |

Fields Cozy doesn't offer are left out of the score; no inventing.

## How it works

1. **Paired snapshot at each spot check.** When a spot check is saved, both sources are asked
   for that item at the same moment (or the latest cached answer is used and its age stored).
   Each check row holds: time, item, in-game lowest, shops seen, each source's lowest / typical
   / listing count, and each source's data age.
2. **Background pairs.** On each normal price refresh, items both sources cover are logged side
   by side (one row per item per source per day, as now). That gives trend lines to compare
   without any typing.
3. **Scores per source** (only from checks where that source had a price):
   - **Accuracy:** median absolute % error of the lowest ask vs the game; share of checks
     within 5%.
   - **Freshness:** median data age at check time; share of checks where the source's
     cheapest listing was already gone in game (source lower than anything in game by over 5%).
   - **Typical vs real trades:** median % gap between typical / usual and the sale or buy
     prices in own trades.
   - **Coverage:** share of owned and watched items (NX / Deco especially) that have a price.
   - **Trend agreement:** over 7 days, does each source's price move the same way as the spot
     checks? Which source moves first (by days) when the price shifts?
4. **Sources tab** in the app:
   - Score cards per source and a plain verdict ("mesos.watch closer on 14 of 20 checks,
     median error 3% vs 8%").
   - Per-item table (game vs each source, with error colours).
   - Chart of each source vs the spot checks over time for one item, following the dataviz
     rules: one axis, two series plus points for spot checks, end labels, a table next to it.
   - The verdict only shows once there are 15 or more spot checks; before that it says how
     many are still needed.

## How much data is needed

About **20–30 spot checks over two weeks**, spread over about 10 items: some cheap and busy,
some rare NX, and at least 2 seasonal items. Busy items show freshness; rare ones show
coverage and accuracy where data is thin. That's about 2–3 checks a day while already in the
FM.

## Assumptions and constraints

- **Cozy API terms are unknown until the key and rules arrive.** Caching, storing a log and
  credit wording follow their rules. If they forbid keeping a log, the comparison uses
  same-moment pairs only and stores just the scores.
- mesos.watch limits: 1,000 market calls a day, 60 a minute. Spot checks use a few calls a day.
  Paired snapshots reuse the 15-minute cache.
- Cozy limits (second-hand from public projects, to confirm): per-world prices (Windia), a
  next-update time to respect, a per-IP item limit. The app calls only after `next_update_at`.
- Everything stays on this PC. Nothing from either source is republished; the comparison
  results are for personal use.
- Screen pixels only, same as the rest of the app (shop reading included, if built).
- World: Windia for both sources.

## Cost

- Cozy Markets API: unknown (application pending). Flag before building if it's paid.
- mesos.watch Merchant: already paid as part of the one-month trial. No extra cost.
- Everything else: free (stdlib, existing PySide6 charts).

## Build steps (after approval and a key)

1. `cozy.py`-style source in `market.py`: fetch, normalise to the same fields, respect
   `next_update_at`, store the key with DPAPI like the mesos.watch token. Credit line
   "Prices from Cozy Markets" with link wherever its prices show.
2. `spot_checks` table plus a "Spot check" dialog (item name with completer, lowest price,
   shops seen; paired snapshot saved on OK).
3. Scoring functions (pure, offline-tested with fake data in `test_market.py`).
4. Sources tab: cards, per-item table, chart.
5. Two weeks of spot checks, then the verdict feeds the end-of-January mesos.watch decision.

## Next Session Start Here

- Waiting on: the Cozy Markets key (reviewed by hand) and the user's OK on this plan.
- When the key arrives: paste Cozy's rules and API docs (their site refuses automated
  reading, so it can't be fetched), enter the key in the app yourself, then build steps 1–4.
- Meanwhile spot checks could start with mesos.watch alone (step 2 doesn't need Cozy), so
  there's a head start on data when the key comes.


## Update Dec 31: Cozy facts from the API docs (pasted by the user)
- Endpoints (Windia by default, `?world=zenith` for Zenith): `/usual-prices` (every item:
  usual, basis "listed" or "sold", window day / 3d / week, this week's listings and sales,
  game_id for matching), `/items/{id}` (adds change_7d, low_7d / high_7d, 30 daily usual
  prices), `/trends` (group indexes, movers, most traded), `/scammers`.
- New files every 6 hours (00:00, 06:00, 12:00, 18:00 UTC); ETag / 304; 60 requests a minute
  per endpoint. No live listings, so freshness favours mesos.watch; Cozy's strengths are its
  30-day history, weekly sales and coverage.
- Rules: credit appreciated, key private, go easy, don't resell or share the data set, don't
  claim to be Cozy, prices are estimates.
- Built: the Cozy source and column (see ROADMAP "Done Dec 31"). Next for the comparison:
  the spot-check dialog (step 2) snapshots mesos.watch and Cozy together.
