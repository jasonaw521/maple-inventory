# Inventory value and market companion: plan (v1, Dec 29, 2026)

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

## Next Session Start Here
- Waiting for Jason's answers: (1) what "inventory sorting" means; (2) data path (own Owl scans
  first, and/or email MeowDB).
- Suggested build order: Phase 1 (health + sorting) → Phase 2 (price log + F9 Owl scan) →
  Phase 3 (signals + lifecycle calendar).
- Before building the F9 Owl scan, Jason saves 3–4 screenshots of Free Market / Owl search
  results (different items, page counts) to `recordings\`.
