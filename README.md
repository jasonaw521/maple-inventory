<p align="center"><img src="assets/mims_logo_256.png" width="200" alt="MIMS logo"></p>

# MIMS: MapleStory Inventory Management System

A personal Windows desktop app for keeping track of a MapleStory Classic inventory
(world: Windia) and its market value. It is built for one player's own trading.
There is no public website and the app is not distributed.

- **Scan:** in the game, open the inventory and press F8, then rest the cursor on each
  item. The app reads item names from the tooltips on screen and keeps a local list.
  It reads screen pixels only. It never opens the game's process, files or memory,
  and it never sends the game any keys or clicks.
- **Manage:** categories (flip, held, investment, keep), price paid, profit, items
  whose value may be at risk, a watchlist, box value and inventory value over time.
- **Prices** show in the app's own windows, next to owned and watched items, with the
  source credited where they appear.

## Credits

- **Logo and theme:** the MIMS badge (`assets/`) is fan art made for this project; the
  chest and bag medallions are cut from it.

- **Prices from [Cozy Markets](https://cozy.markets).** Free Market prices through the
  Cozy Markets Data API (usual prices, 30-day histories, scammer list), with the user's own
  key, following Cozy Markets' usage rules: the key stays private (encrypted on the user's
  PC), files are fetched only when Cozy makes new ones (every 6 hours), and the local copy
  is for this app only, never shared or resold.
- Prices from [mesos.watch](https://mesos.watch), through its API on a paid plan.
- Prices and trends from [MesoWatch](https://meso.watch), through its free public API,
  used under its terms. Each price links to its MesoWatch item page.
- Item names: data from [OSMS Data Explorer](https://osmsdataexplorer.com), CC BY 4.0.
- Crate contents and news: read from Nexon's [MapleStory Classic World news](https://www.nexon.com/maplestory/news)
  (the index at most once an hour, each post once); only titles, Nexon's summaries, crate and
  item names, rates and sale dates are kept, locally.
- MapleStory, its item names and its item pictures are © Nexon.

This is an unofficial fan-made tool. It is not affiliated with, endorsed by or sponsored
by Nexon, Cozy Markets, mesos.watch, MesoWatch or OSMS.

## Data

Everything stays on this PC. The item database, settings, price log, scan recordings
and API keys are not in this repository. API keys are stored encrypted with Windows
DPAPI.
