"""Dataset builder for non-pump.fun pools (letsbonk, LaunchLab, Meteora, PumpSwap, ...)
recorded by lab/pools.py. Works on the USD price path of trades; costs are a
fee + price-impact model from the pool's initial reserve.

Same leakage rules as dataset.py: features at T only see trades <= t0 + T.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import pandas as pd

from .dataset import ExitRule, exit_grid, iter_raw
from .gecko import iso_ms

GENERIC_FEATURES = [
    "n_trades", "n_buys", "n_sells", "buy_count_ratio", "buy_usd", "sell_usd", "net_flow_usd",
    "uniq_buyers", "uniq_sellers", "trades_per_trader", "avg_buy_usd", "max_buy_usd", "small_buy_share",
    "flow_last30_usd", "sells_last30_share", "secs_since_last_trade", "ret_since_first",
    "drawdown_from_peak", "top_buyer_share", "top5_buyer_share", "init_reserve_usd", "init_fdv_usd",
    "discovery_lag_s", "hour_utc", "quote_is_sol", "creator_like_first_buyer_share",
]
WSOL = "So11111111111111111111111111111111111111112"


def load_pools(paths) -> dict:
    pools, polls, done = {}, defaultdict(list), set()
    for r in iter_raw(paths):
        k = r.get("_k")
        if k == "pool" and r.get("pool") not in pools:
            pools[r["pool"]] = r
        elif k == "gpoll" and r.get("pool"):
            polls[r["pool"]].append(r)
        elif k == "t0" and r.get("pool"):
            done.add(r["pool"])
    out = {}
    for p, meta in pools.items():
        if p not in done:
            continue  # trades never fully fetched -> unusable (not "no trades")
        seen, tr = set(), []
        for pl in sorted(polls[p], key=lambda x: x["_t"]):
            for x in reversed(pl.get("trades") or []):
                key = (x.get("tx"), x.get("kind"), x.get("from_amt"), x.get("to_amt"), x.get("trader"))
                if key in seen or not x.get("ts"):
                    continue
                seen.add(key)
                buy = x.get("kind") == "buy"
                try:
                    price = float(x.get("p_to_usd") if buy else x.get("p_from_usd"))
                    usd = float(x.get("usd") or 0)
                    tok = float(x.get("to_amt") if buy else x.get("from_amt"))
                except (TypeError, ValueError):
                    continue
                if not (price > 0):
                    continue
                tr.append((iso_ms(x["ts"]), 1.0 if buy else 0.0, usd, tok, price, x.get("block") or 0,
                           x.get("trader") or ""))
        tr.sort(key=lambda r: (r[0], r[5]))
        out[p] = {"meta": meta, "t0": iso_ms(meta["pool_created_at"]) if meta.get("pool_created_at") else meta["_t"],
                  "arr": np.array([r[:5] for r in tr], float).reshape(-1, 5), "who": [r[6] for r in tr]}
    return out


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def features_at(p: dict, T: float) -> dict:
    t0, a_all, who_all = p["t0"], p["arr"], p["who"]
    cut = t0 + T * 1000
    i = int(np.searchsorted(a_all[:, 0], cut, side="right")) if len(a_all) else 0
    a, who = a_all[:i], who_all[:i]
    buys = a[:, 1] == 1 if i else np.zeros(0, bool)
    f = {}
    f["n_trades"], f["n_buys"], f["n_sells"] = i, int(buys.sum()), int((~buys).sum())
    f["buy_count_ratio"] = f["n_buys"] / i if i else np.nan
    f["buy_usd"] = a[buys, 2].sum() if i else 0.0
    f["sell_usd"] = a[~buys, 2].sum() if i else 0.0
    f["net_flow_usd"] = f["buy_usd"] - f["sell_usd"]
    bw = {w for w, b in zip(who, buys) if b}
    f["uniq_buyers"] = len(bw)
    f["uniq_sellers"] = len({w for w, b in zip(who, buys) if not b})
    ut = len(set(who))
    f["trades_per_trader"] = i / ut if ut else np.nan
    f["avg_buy_usd"] = a[buys, 2].mean() if f["n_buys"] else 0.0
    f["max_buy_usd"] = a[buys, 2].max() if f["n_buys"] else 0.0
    f["small_buy_share"] = float((a[buys, 2] < 10).mean()) if f["n_buys"] else np.nan
    l30 = a[:, 0] > cut - 30_000 if i else np.zeros(0, bool)
    f["flow_last30_usd"] = (a[l30 & buys, 2].sum() - a[l30 & ~buys, 2].sum()) if i else 0.0
    n30 = int(l30.sum())
    f["sells_last30_share"] = float((l30 & ~buys).sum() / n30) if n30 else np.nan
    f["secs_since_last_trade"] = (cut - a[-1, 0]) / 1000 if i else T
    f["ret_since_first"] = a[-1, 4] / a[0, 4] - 1 if i else 0.0
    f["drawdown_from_peak"] = a[-1, 4] / a[:, 4].max() - 1 if i else 0.0
    net: dict[str, float] = defaultdict(float)
    for w, row in zip(who, a):
        net[w] += row[3] if row[1] == 1 else -row[3]
    pos = np.array(sorted((v for v in net.values() if v > 0), reverse=True))
    tot = pos.sum()
    f["top_buyer_share"] = pos[0] / tot if tot > 0 else np.nan
    f["top5_buyer_share"] = pos[:5].sum() / tot if tot > 0 else np.nan
    m = p["meta"]
    f["init_reserve_usd"] = _f(m.get("reserve_usd"))
    f["init_fdv_usd"] = _f(m.get("fdv_usd"))
    f["discovery_lag_s"] = (m["_t"] - t0) / 1000
    f["hour_utc"] = (t0 // 3_600_000) % 24
    f["quote_is_sol"] = float(m.get("quote") == WSOL)
    first = who[0] if who else None
    f["creator_like_first_buyer_share"] = (net.get(first, 0) / tot) if (first and tot > 0) else np.nan
    f["dex"] = m.get("dex", "")
    return f


def simulate(p: dict, T: float, rules: list[ExitRule], size_usd: float = 10.0, fee: float = 0.01,
             fixed_usd: float = 0.3, latency_ms: int = 1500) -> np.ndarray:
    a = p["arr"]
    t_e = p["t0"] + T * 1000 + latency_ms
    i = int(np.searchsorted(a[:, 0], t_e, side="left")) if len(a) else 0
    out = np.full(len(rules), np.nan)
    if i == 0 or i >= len(a):
        # no price yet at entry time, or nothing after entry -> flat: fees only
        if i > 0:
            out[:] = -(2 * fee) - fixed_usd / size_usd
        return out
    p_e = a[i - 1, 4]
    reserve = _f(p["meta"].get("reserve_usd"))
    impact = size_usd / reserve if reserve and reserve > 0 else 0.02
    path, ts = a[i:, 4] / p_e, a[i:, 0]
    peak = np.maximum.accumulate(path)
    net = path * (1 - fee - impact) / (1 + fee + impact) - fixed_usd / size_usd
    for k, r in enumerate(rules):
        trig = ts >= t_e + r.max_min * 60_000
        if r.tp:
            trig |= path >= r.tp
        if r.sl:
            trig |= path <= r.sl
        if r.trail:
            trig |= (peak >= 1.5) & (path <= peak * (1 - r.trail))
        hit = np.flatnonzero(trig)
        if len(hit):
            j = hit[0]
            if ts[j] >= t_e + r.max_min * 60_000 and j > 0:
                j -= 1
            j2 = int(np.searchsorted(ts, ts[j] + latency_ms, side="left"))
            j2 = min(max(j2, j), len(ts) - 1)
            out[k] = net[j2] - 1
        else:
            out[k] = net[-1] - 1
    return out


def build(pools: dict, decision_secs=(60, 120, 300), track_minutes: float = 30) -> tuple[pd.DataFrame, list]:
    rules = [r for r in exit_grid() if r.max_min <= track_minutes]
    rows = []
    for pid, p in sorted(pools.items(), key=lambda kv: kv[1]["t0"]):
        lag = (p["meta"]["_t"] - p["t0"]) / 1000
        for T in decision_secs:
            if lag > T:
                continue  # we only learned about the pool after T: not tradable at T live
            f = features_at(p, T)
            ret = simulate(p, T, rules)
            row = {"mint": p["meta"].get("mint"), "pool": pid, "t0": p["t0"], "T": T, **f}
            for r, v in zip(rules, ret):
                row["r_" + r.name] = v
            rows.append(row)
    df = pd.DataFrame(rows)
    if len(df):
        for d in sorted(df["dex"].unique()):
            df["dex_" + d] = (df["dex"] == d).astype(float)
    return df, rules
