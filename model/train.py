"""Train, backtest and forecast: price change of every busy item 3 and 7 days ahead.

- Baselines: hold (no change), momentum (the last 7 days continue), mean reversion (they
  reverse). Models: ridge regression (readable reasons) and gradient-boosted trees.
- Walk-forward backtest: for each test day, train only on rows whose outcome was known by
  then (day + horizon <= test day); never on the future.
- Scored by the daily rank correlation (do predicted-best items really do best?) and by a
  trade test: buy what's predicted to clear the fee bar, after the 3% shop fee and a 2%
  buy-sell gap.
- News check: the average price move around crate sale starts and ends, patches and events.
- Writes forecasts (table) and model/out/report.md + status.json (local only: built from
  Cozy's data). "go" is true only when a model beats every baseline on enough test days.
Functions only.
"""
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from model import features

OUT = Path(__file__).resolve().parent / "out"
SHOP_FEE = 0.03
GAP = 0.02                        # buying at the lowest ask, selling just under the next
BAR = math.log((1 + GAP + 0.03) / (1 - SHOP_FEE))   # predicted gain needed: fees + 3%
MIN_TRAIN_DAYS = 10
MIN_TEST_DAYS = 14                # for a "go"
MIN_IC = 0.03
STEP_DAYS = 3                     # refit every 3 test days


def ridge():
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                         StandardScaler(), Ridge(alpha=10.0))


def trees():
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                         min_samples_leaf=40, l2_regularization=1.0,
                                         random_state=0)


MODELS = {"ridge": ridge, "trees": trees}
COL = features.COL


def baselines(x):
    r7 = np.nan_to_num(x[:, COL["r7"]])
    return {"hold": np.zeros(len(x)), "momentum": r7, "reversion": -r7}


def ranks(values):
    order = np.argsort(values, kind="stable")
    out = np.empty(len(values))
    out[order] = np.arange(len(values))
    return out


def rank_corr(pred, real):
    if len(pred) < 5 or np.all(pred == pred[0]):
        return math.nan
    a, b = ranks(pred), ranks(real)
    return float(np.corrcoef(a, b)[0, 1])


def net(real_log):
    return np.exp(real_log) * (1 - SHOP_FEE) - 1 - GAP


def backtest(data, h):
    """{model: {"ic": mean daily rank corr, "days": n, "trades": n, "trade_net": mean,
    "hit": share of trades that made money}}."""
    x, y, days = data["rows"], data["targets"][h], np.array(data["days"])
    known = ~np.isnan(y)
    labelled = sorted(set(days[known]))
    if len(labelled) <= MIN_TRAIN_DAYS:
        return {}
    test_days = labelled[MIN_TRAIN_DAYS:]
    scores = {name: {"ics": [], "nets": []} for name in list(MODELS) + ["hold", "momentum",
                                                                         "reversion"]}
    fitted = {}
    for n, day in enumerate(test_days):
        cutoff = (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=h)).strftime("%Y-%m-%d")
        train = known & (days <= cutoff)
        test = known & (days == day)
        if train.sum() < 200 or test.sum() < 5:
            continue
        if n % STEP_DAYS == 0 or not fitted:
            fitted = {name: make().fit(x[train], y[train]) for name, make in MODELS.items()}
        preds = {name: model.predict(x[test]) for name, model in fitted.items()}
        preds.update(baselines(x[test]))
        for name, pred in preds.items():
            scores[name]["ics"].append(rank_corr(pred, y[test]))
            picks = pred >= BAR
            if picks.any():
                scores[name]["nets"] += list(net(y[test][picks]))
    result = {}
    for name, s in scores.items():
        ics = [v for v in s["ics"] if not math.isnan(v)]
        nets = s["nets"]
        result[name] = {"ic": float(np.mean(ics)) if ics else math.nan, "days": len(ics),
                        "trades": len(nets),
                        "trade_net": float(np.mean(nets)) if nets else math.nan,
                        "hit": float(np.mean([v > 0 for v in nets])) if nets else math.nan}
    return result


def verdict(scores):
    """(go, best model, why)."""
    if not scores:
        return False, None, "not enough days with known outcomes yet"
    best = max(MODELS, key=lambda m: -1 if math.isnan(scores[m]["ic"]) else scores[m]["ic"])
    b = scores[best]
    bars = [scores[k]["ic"] for k in ("hold", "momentum", "reversion")
            if not math.isnan(scores[k]["ic"])]
    if b["days"] < MIN_TEST_DAYS:
        return False, best, f"only {b['days']} test days (need {MIN_TEST_DAYS})"
    if math.isnan(b["ic"]) or b["ic"] < MIN_IC or any(b["ic"] <= v for v in bars):
        return False, best, "doesn't beat the simple rules"
    if not b["trades"] or math.isnan(b["trade_net"]) or b["trade_net"] <= 0:
        return False, best, "its trades don't make money after fees"
    return True, best, "beats hold, momentum and reversion, and trades pay after fees"


def reasons(model, row, top=3):
    """'pushes up: 7-day change, listings; pushes down: its crate is on sale' from the
    ridge model's standardised contributions."""
    imputer, scaler, reg = model[0], model[1], model[2]
    z = scaler.transform(imputer.transform(row.reshape(1, -1)))[0]
    parts = z * reg.coef_
    order = np.argsort(-np.abs(parts))[:top]
    up = [features.WORDS[features.NAMES[i]] for i in order if parts[i] > 0]
    down = [features.WORDS[features.NAMES[i]] for i in order if parts[i] < 0]
    bits = []
    if up:
        bits.append("pushes up: " + ", ".join(up))
    if down:
        bits.append("pushes down: " + ", ".join(down))
    return "; ".join(bits)


def forecast(con, data, best, made_at):
    """Fit on everything known, predict each item's newest day (within 2 days of the
    last), store in forecasts. Returns rows written."""
    x, days = data["rows"], np.array(data["days"])
    items = np.array(data["items"])
    last = data["last_day"]
    recent = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=2)).strftime("%Y-%m-%d")
    newest = {}
    for i, (item, day) in enumerate(zip(items, days)):
        if day >= recent and (item not in newest or day > days[newest[item]]):
            newest[item] = i
    if not newest:
        return 0
    idx = np.array(list(newest.values()))
    written = []
    for h in features.HORIZONS:
        y = data["targets"][h]
        known = ~np.isnan(y)
        if known.sum() < 200:
            continue
        explain = ridge().fit(x[known], y[known])
        main = explain if best.get(h) in (None, "ridge") else trees().fit(x[known], y[known])
        pred = main.predict(x[idx])
        for j, i in enumerate(idx):
            written.append((made_at, int(items[i]), data["names"].get(items[i]), h,
                            float((math.exp(pred[j]) - 1) * 100), best.get(h) or "ridge",
                            reasons(explain, x[i])))
    with con:
        con.executemany("INSERT OR REPLACE INTO forecasts (made_at, item_id, name, horizon, "
                        "expected, model, reasons) VALUES (?, ?, ?, ?, ?, ?, ?)", written)
        con.execute("DELETE FROM forecasts WHERE made_at < ?",
                    ((datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d"),))
    return len(written)


def event_study(con, data, crates_cache=features.CRATES_CACHE):
    """[(event, n, mean % after 3, 7, 14 days)]: price moves of the items involved, from
    the day before each event."""
    names = data["names"]
    by_item = {}
    for i, (item, day) in enumerate(zip(data["items"], data["days"])):
        by_item.setdefault(item, {})[day] = data["rows"][i, features.COL_LOGP]
    crate_items, runs = features.load_crates(con, crates_cache)
    members = {}
    for item_id, name in names.items():
        for crate, _ in crate_items.get(name) or []:
            members.setdefault(crate, []).append(item_id)
    events = []
    for crate, spans in runs.items():
        for starts, ends in spans:
            events.append(("crate sale starts", starts[:10], members.get(crate, [])))
            if ends[:4] != "9999":
                events.append(("crate sale ends", ends[:10], members.get(crate, [])))
    everyone = list(by_item)
    for at, category in con.execute("SELECT at, category FROM news WHERE category IN "
                                    "('update', 'events', 'maintenance')"):
        events.append((f"{category} post", at[:10], everyone))
    table = {}
    for kind, day, ids in events:
        start = datetime.strptime(day, "%Y-%m-%d")
        before = (start - timedelta(days=1)).strftime("%Y-%m-%d")
        for item in ids:
            series = by_item.get(item) or {}
            if before not in series:
                continue
            for k in (3, 7, 14):
                after = (start + timedelta(days=k)).strftime("%Y-%m-%d")
                if after in series:
                    table.setdefault((kind, k), []).append(series[after] - series[before])
    out = []
    for kind in sorted({k for k, _ in table}):
        moves = [table.get((kind, k), []) for k in (3, 7, 14)]
        out.append((kind, max(len(m) for m in moves),
                    *[(math.exp(np.mean(m)) - 1) * 100 if m else math.nan for m in moves]))
    return out


def movers(con, data, limit=15):
    """Busiest items (most mesos traded in the newest snapshot) with their latest
    3/7/14-day moves: the swing watch list."""
    made = con.execute("SELECT MAX(made_at) FROM cozy_snapshots").fetchone()[0]
    if not made:
        return []
    rows = con.execute("SELECT item_id, name, usual, sales, listings FROM cozy_snapshots "
                       "WHERE made_at = ? AND sales IS NOT NULL ORDER BY usual * sales DESC LIMIT ?",
                       (made, limit)).fetchall()
    latest = {}
    for i, item in enumerate(data["items"]):
        latest[item] = i
    out = []
    for item_id, name, usual, sales, listings in rows:
        i = latest.get(item_id)
        get = (lambda f: (math.exp(data["rows"][i, features.COL[f]]) - 1) * 100
               if i is not None and not math.isnan(data["rows"][i, features.COL[f]])
               else math.nan)
        out.append((name, usual, sales, listings, get("r3"), get("r7"), get("r14")))
    return out


def pct(v):
    return "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:+.1f}%"


def report_text(data, results, verdicts, events, busy, written, made_at):
    lines = [f"# MIMS model report ({made_at})", "",
             f"Data: {len(set(data['items']))} items, {len(set(data['days']))} days "
             f"({min(data['days']) if data['days'] else '-'} to {data['last_day'] or '-'}), "
             f"{len(data['days'])} item-days.", ""]
    for h in features.HORIZONS:
        go, best, why = verdicts[h]
        lines += [f"## {h}-day ahead: {'GO' if go else 'not yet'} ({why})", "",
                  "| Model | Rank corr | Test days | Trades | Avg trade after fees | Won |",
                  "|---|---|---|---|---|---|"]
        for name, s in (results.get(h) or {}).items():
            lines.append(f"| {name}{' (best)' if name == best else ''} | "
                         f"{'-' if math.isnan(s['ic']) else f'{s['ic']:.3f}'} | {s['days']} | "
                         f"{s['trades']} | {pct(s['trade_net'] * 100 if s['trades'] else math.nan)}"
                         f" | {pct(s['hit'] * 100 if s['trades'] else math.nan).lstrip('+')} |")
        lines.append("")
    lines += ["## Around news (average price move of the items involved)", "",
              "| Event | Item-events | After 3 days | 7 days | 14 days |", "|---|---|---|---|---|"]
    lines += [f"| {k} | {n} | {pct(a)} | {pct(b)} | {pct(c)} |" for k, n, a, b, c in events]
    lines += ["", "## Busiest items now (swing watch, by mesos traded)", "",
              "| Item | Usual | Sales | Listings | 3d | 7d | 14d |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {n} | {u:,.0f} | {s} | {li} | {pct(a)} | {pct(b)} | {pct(c)} |"
              for n, u, s, li, a, b, c in busy if u]
    lines += ["", f"Forecast rows written: {written}. Forecasts are experimental until a "
              "horizon says GO; trade tests assume the 3% shop fee and a 2% buy-sell gap."]
    return "\n".join(lines) + "\n"


def run(con, out_dir=OUT, now=None, app_cache=features.APP_COZY_CACHE,
        crates_cache=features.CRATES_CACHE):
    """Build, backtest, forecast, report. Returns a short status line."""
    now = now or datetime.now()
    made_at = now.strftime("%Y-%m-%d %H:%M")
    data = features.build(con, app_cache, crates_cache)
    if not len(data["days"]):
        return "no price data yet"
    results, verdicts, best = {}, {}, {}
    for h in features.HORIZONS:
        results[h] = backtest(data, h)
        verdicts[h] = verdict(results[h])
        best[h] = verdicts[h][1]
    written = forecast(con, data, best, made_at)
    events = event_study(con, data, crates_cache)
    busy = movers(con, data)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.md").write_text(
        report_text(data, results, verdicts, events, busy, written, made_at), encoding="utf-8")
    status = {"made_at": made_at, "items": len(set(data["items"])),
              "days": len(set(data["days"])), "samples": len(data["days"]),
              "horizons": {str(h): {"go": verdicts[h][0], "best": verdicts[h][1],
                                    "why": verdicts[h][2], "scores": results[h]}
                           for h in features.HORIZONS}}
    (out_dir / "status.json").write_text(json.dumps(status, indent=1, default=str),
                                         encoding="utf-8")
    return (f"{status['items']} items, {status['days']} days; "
            + ", ".join(f"{h}d {'GO' if verdicts[h][0] else 'not yet'}"
                        for h in features.HORIZONS) + f"; {written} forecasts")


if __name__ == "__main__":          # python -m model.train (from the project folder)
    import inventory_db as db
    print(run(db.connect(db.DB_FILE)))
