"""Turn raw recorder files into per-token event streams, point-in-time features
and simulated trade outcomes.

Leakage rules (enforced here, tested in tests/):
  * features for decision time T use only trades with t <= launch + T
  * cross-token features (creator history, smart wallets, bot wallets, market
    heat) use only tokens whose tracking window CLOSED before this launch
  * entry happens after an extra latency, at the next observed curve state
"""
from __future__ import annotations

import gzip
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import curve


@dataclass
class Token:
    mint: str
    t0: int
    creator: str
    name: str
    symbol: str
    dev_sol: float
    dev_tok: float
    v_sol0: float
    v_tok0: float
    uri: str = ""
    meta: dict = field(default_factory=dict)
    migrated_t: int | None = None
    dex: dict = field(default_factory=dict)
    # trades: columns t, buy(1/0), sol, tok, v_sol, v_tok, new_bal ; trader list kept separately
    tr: np.ndarray | None = None
    traders: list = field(default_factory=list)
    dense_until: int | None = None   # unix s; after this only a subsample of trades (price path) exists


def iter_raw(paths) -> "iter[dict]":
    for p in sorted(paths):
        with gzip.open(p, "rt") as f:
            try:
                for line in f:
                    try:
                        yield json.loads(line)
                    except ValueError:
                        continue
            except (EOFError, OSError):
                continue  # truncated file from a killed run: keep what was readable


def _num(x, default=np.nan):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def load_tokens(paths, min_polls: int = 3) -> dict[str, Token]:
    """min_polls: drop GeckoTerminal-sourced tokens from short smoke runs (fewer polls = shorter window)."""
    toks: dict[str, Token] = {}
    rows: dict[str, list] = defaultdict(list)
    who: dict[str, list] = defaultdict(list)
    t0s: dict[str, dict] = {}
    gpolls: dict[str, list] = defaultdict(list)
    creates_sig: dict[str, str] = {}
    for r in iter_raw(paths):
        k = r.get("_k")
        m = r.get("mint")
        if not m:
            continue
        if k == "create":
            if m in toks:
                continue
            toks[m] = Token(
                mint=m, t0=int(r["_t"]), creator=r.get("traderPublicKey") or "",
                name=str(r.get("name") or ""), symbol=str(r.get("symbol") or ""),
                dev_sol=_num(r.get("solAmount"), 0.0), dev_tok=_num(r.get("initialBuy"), 0.0),
                v_sol0=_num(r.get("vSolInBondingCurve")), v_tok0=_num(r.get("vTokensInBondingCurve")),
                uri=str(r.get("uri") or ""))
            creates_sig[m] = r.get("signature") or ""
        elif k == "trade":
            vs, vt = _num(r.get("vSolInBondingCurve")), _num(r.get("vTokensInBondingCurve"))
            if not (np.isfinite(vs) and np.isfinite(vt)):
                continue  # post-migration AMM trades lack curve state
            rows[m].append((int(r["_t"]), 1.0 if r.get("txType") == "buy" else 0.0,
                            _num(r.get("solAmount"), 0.0), _num(r.get("tokenAmount"), 0.0),
                            vs, vt, _num(r.get("newTokenBalance"))))
            who[m].append(r.get("traderPublicKey") or "")
        elif k == "migrate":
            if m in toks and toks[m].migrated_t is None:
                toks[m].migrated_t = int(r["_t"])
            elif m not in toks:
                rows.setdefault("__migr__" + m, []).append(int(r["_t"]))
        elif k == "t0":
            t0s[m] = r
        elif k == "gpoll":
            gpolls[m].append(r)
        elif k == "meta":
            toks.setdefault(m, None)  # meta may arrive before create only in theory
            if toks.get(m) is not None:
                toks[m].meta = r
        elif k == "dex":
            if toks.get(m) is not None:
                toks[m].dex = r
    toks = {m: t for m, t in toks.items() if t is not None}
    for m, polls in gpolls.items():
        if m in toks and m not in rows:
            rr, ww, gaps = _from_gecko(toks[m], polls, creates_sig.get(m, ""))
            rows[m], who[m] = rr, ww
            if m in t0s:
                t0s[m]["gaps"] = gaps
    if t0s:
        # RPC mode: only tokens whose trades were actually fetched are usable (a token
        # without a t0 record was skipped, NOT necessarily untraded)
        toks = {m: t for m, t in toks.items() if m in t0s and
                not (t0s[m].get("src") == "gecko" and t0s[m].get("polls", 0) < min_polls)}
        for m, t in toks.items():
            bt = t0s[m].get("create_block_time")
            if bt:
                t.t0 = int(bt) * 1000
            t.dense_until = t0s[m].get("dense_until")
    for m, t in toks.items():
        rr = rows.get(m, [])
        if rr:
            order = np.argsort([x[0] for x in rr], kind="stable")
            t.tr = np.asarray(rr, dtype=float)[order]
            w = who[m]
            t.traders = [w[i] for i in order]
        else:
            t.tr = np.zeros((0, 7))
            t.traders = []
    return toks


def _from_gecko(tok: Token, polls: list[dict], create_sig: str):
    """Merge GeckoTerminal trade polls into curve-state rows.

    Reserves are rebuilt from the create state with constant product
    (k = vSol*vTok is invariant on the pump.fun curve). After a gap (a poll that
    hit the 300-trade cap without overlapping the previous one) the state is
    re-anchored from that trade's execution price.
    """
    from .gecko import iso_ms
    seen, items, gaps = set(), [], 0
    prev_newest = None
    for p in sorted(polls, key=lambda x: x["_t"]):
        tr = p.get("trades") or []
        if tr and prev_newest is not None and len(tr) >= 300:
            oldest = min(iso_ms(x["ts"]) for x in tr if x.get("ts"))
            if oldest > prev_newest:
                gaps += 1
                items.append(("gap", oldest))
        for x in reversed(tr):  # API returns newest first
            key = (x.get("tx"), x.get("kind"), x.get("from_amt"), x.get("to_amt"), x.get("trader"))
            if key in seen or not x.get("ts") or x.get("tx") == create_sig:
                continue
            seen.add(key)
            items.append(("t", x))
        if tr:
            newest = max(iso_ms(x["ts"]) for x in tr if x.get("ts"))
            prev_newest = newest if prev_newest is None else max(prev_newest, newest)
    trs = [x for kind, x in items if kind == "t"]
    gap_times = sorted(x for kind, x in items if kind == "gap")
    trs.sort(key=lambda x: (iso_ms(x["ts"]), x.get("block") or 0))
    vs, vt = tok.v_sol0, tok.v_tok0
    if not (np.isfinite(vs) and np.isfinite(vt)):
        vs, vt = curve.INITIAL_VIRTUAL_SOL, curve.INITIAL_VIRTUAL_TOKENS
    k = vs * vt
    bal: dict[str, float] = {}
    if tok.creator and tok.dev_tok > 0:
        bal[tok.creator] = tok.dev_tok
    rows, who = [], []
    gi = 0
    last_ms, sub = None, 0
    for x in trs:
        ms = iso_ms(x["ts"])
        buy = x.get("kind") == "buy"
        try:
            fa, ta = float(x.get("from_amt") or 0), float(x.get("to_amt") or 0)
        except ValueError:
            continue
        sol, tokamt = (fa, ta) if buy else (ta, fa)
        if sol <= 0 or tokamt <= 0:
            continue
        if gi < len(gap_times) and ms >= gap_times[gi]:
            gi += 1
            p = sol / tokamt
            vs, vt = (k * p) ** 0.5, (k / p) ** 0.5
        vt = vt - tokamt if buy else vt + tokamt
        if vt <= 0:
            continue
        # missing trades / rounding can drift the rebuilt state; the curve can never
        # hold more tokens than at launch, so clamp and re-anchor from execution price
        if vt > curve.INITIAL_VIRTUAL_TOKENS:
            p = sol / tokamt
            vt = min(curve.INITIAL_VIRTUAL_TOKENS, (k / p) ** 0.5)
        vs = k / vt
        w = x.get("trader") or ""
        bal[w] = max(0.0, bal.get(w, 0.0) + (tokamt if buy else -tokamt))
        sub = sub + 1 if ms == last_ms else 0
        last_ms = ms
        rows.append((ms + min(sub, 999), 1.0 if buy else 0.0, sol, tokamt, vs, vt, bal[w]))
        who.append(w)
    return rows, who, gaps


# ---------------------------------------------------------------- features
FEATURES = [
    # dev / creator
    "dev_buy_sol", "dev_buy_pct", "dev_sold_frac", "dev_sold_any", "creator_prev_launches",
    "creator_prev_winners",
    # flow
    "n_trades", "n_buys", "n_sells", "buy_count_ratio", "buy_sol", "sell_sol", "net_flow_sol",
    "uniq_buyers", "uniq_sellers", "trades_per_trader", "avg_buy_sol", "max_buy_sol",
    "small_buy_share", "flow_last30_sol", "sells_last30_share", "secs_since_last_trade",
    # curve / price
    "progress", "mcap_sol", "ret_since_launch", "drawdown_from_peak", "prog_speed_per_min",
    "prog_accel",
    # holders
    "top1_share", "top5_share", "top10_share", "holders",
    "bundle_share_2s", "buys_first_5s",
    # wallets (point-in-time, from past tokens only)
    "smart_early_buyers", "bot_trader_share",
    # metadata
    "has_twitter", "has_telegram", "has_website", "n_socials", "desc_len", "name_len",
    "symbol_len", "symbol_upper",
    # regime
    "hour_utc", "launches_last10m",
]


def features_at(tok: Token, T: float, ctx: dict) -> dict:
    tcut = tok.t0 + T * 1000
    tr = tok.tr
    n_all = len(tr)
    idx = int(np.searchsorted(tr[:, 0], tcut, side="right")) if n_all else 0
    a = tr[:idx]
    who = tok.traders[:idx]
    f: dict = {}
    buys = a[:, 1] == 1 if idx else np.zeros(0, bool)
    sells = ~buys
    f["dev_buy_sol"] = tok.dev_sol
    f["dev_buy_pct"] = tok.dev_tok / curve.TOTAL_SUPPLY
    dev_mask = np.array([w == tok.creator for w in who], bool) if idx else np.zeros(0, bool)
    dev_sold = a[dev_mask & sells, 3].sum() if idx else 0.0
    f["dev_sold_frac"] = min(1.0, dev_sold / tok.dev_tok) if tok.dev_tok > 0 else 0.0
    f["dev_sold_any"] = float(dev_sold > 0)
    f["creator_prev_launches"] = ctx["creator_launches"].get(tok.creator, 0)
    f["creator_prev_winners"] = ctx["creator_winners"].get(tok.creator, 0)

    f["n_trades"] = idx
    f["n_buys"] = int(buys.sum())
    f["n_sells"] = int(sells.sum())
    f["buy_count_ratio"] = f["n_buys"] / idx if idx else np.nan
    f["buy_sol"] = a[buys, 2].sum() if idx else 0.0
    f["sell_sol"] = a[sells, 2].sum() if idx else 0.0
    f["net_flow_sol"] = f["buy_sol"] - f["sell_sol"]
    bw = {w for w, b in zip(who, buys) if b}
    sw = {w for w, b in zip(who, buys) if not b}
    f["uniq_buyers"] = len(bw)
    f["uniq_sellers"] = len(sw)
    ut = len(set(who))
    f["trades_per_trader"] = idx / ut if ut else np.nan
    f["avg_buy_sol"] = a[buys, 2].mean() if f["n_buys"] else 0.0
    f["max_buy_sol"] = a[buys, 2].max() if f["n_buys"] else 0.0
    f["small_buy_share"] = float((a[buys, 2] < 0.05).mean()) if f["n_buys"] else np.nan
    last30 = a[:, 0] > tcut - 30_000 if idx else np.zeros(0, bool)
    f["flow_last30_sol"] = (a[last30 & buys, 2].sum() - a[last30 & sells, 2].sum()) if idx else 0.0
    n30 = int(last30.sum())
    f["sells_last30_share"] = float((last30 & sells).sum() / n30) if n30 else np.nan
    f["secs_since_last_trade"] = (tcut - a[-1, 0]) / 1000 if idx else T

    v_sol = a[-1, 4] if idx else tok.v_sol0
    v_tok = a[-1, 5] if idx else tok.v_tok0
    p0 = curve.price(tok.v_sol0, tok.v_tok0)
    f["progress"] = curve.progress(v_tok)
    f["mcap_sol"] = curve.mcap_sol(v_sol, v_tok)
    pt = curve.price(v_sol, v_tok)
    f["ret_since_launch"] = pt / p0 - 1 if p0 > 0 else np.nan
    if idx:
        pk = np.max(a[:, 4] / a[:, 5])
        f["drawdown_from_peak"] = pt / pk - 1
    else:
        f["drawdown_from_peak"] = 0.0
    f["prog_speed_per_min"] = f["progress"] / max(T / 60, 1e-9)
    if idx:
        half = tok.t0 + T * 500
        j = int(np.searchsorted(a[:, 0], half, side="right"))
        p_half = curve.progress(a[j - 1, 5]) if j else curve.progress(tok.v_tok0)
        f["prog_accel"] = (f["progress"] - p_half) - (p_half - curve.progress(tok.v_tok0))
    else:
        f["prog_accel"] = 0.0

    # holder balances from newTokenBalance (last value per wallet)
    bal: dict[str, float] = {}
    if tok.creator and tok.dev_tok > 0:
        bal[tok.creator] = tok.dev_tok
    for w, row in zip(who, a):
        if w and np.isfinite(row[6]):
            bal[w] = row[6]
    vals = np.array(sorted((v for v in bal.values() if v > 0), reverse=True))
    S = curve.TOTAL_SUPPLY
    f["top1_share"] = vals[:1].sum() / S
    f["top5_share"] = vals[:5].sum() / S
    f["top10_share"] = vals[:10].sum() / S
    f["holders"] = len(vals)
    early2 = (a[:, 0] <= tok.t0 + 2000) & buys & ~dev_mask if idx else np.zeros(0, bool)
    f["bundle_share_2s"] = a[early2, 3].sum() / S if idx else 0.0
    f["buys_first_5s"] = int(((a[:, 0] <= tok.t0 + 5000) & buys).sum()) if idx else 0

    smart = ctx["smart_wallets"]
    bots = ctx["bot_wallets"]
    f["smart_early_buyers"] = len(bw & smart)
    f["bot_trader_share"] = (sum(1 for w in set(who) if w in bots) / ut) if ut else np.nan

    meta = tok.meta or {}
    tw, tg, web = bool(meta.get("twitter")), bool(meta.get("telegram")), bool(meta.get("website"))
    f["has_twitter"], f["has_telegram"], f["has_website"] = float(tw), float(tg), float(web)
    f["n_socials"] = tw + tg + web
    f["desc_len"] = meta.get("desc_len", np.nan)
    f["name_len"] = len(tok.name)
    f["symbol_len"] = len(tok.symbol)
    f["symbol_upper"] = float(tok.symbol.isupper())
    f["hour_utc"] = (tok.t0 // 3_600_000) % 24
    f["launches_last10m"] = ctx["launch_rate"]
    return f


# ---------------------------------------------------------------- outcomes
@dataclass(frozen=True)
class ExitRule:
    tp: float | None      # take profit as spot multiple of entry spot price (e.g. 2.0)
    sl: float | None      # stop loss as spot multiple (e.g. 0.6)
    max_min: float        # time stop, minutes after entry
    trail: float | None   # after +50%, exit if spot falls this fraction from peak

    @property
    def name(self) -> str:
        return f"tp{self.tp}_sl{self.sl}_t{self.max_min:g}_tr{self.trail}"


def exit_grid() -> list[ExitRule]:
    out = []
    for tp in (1.5, 2.0, 3.0, 5.0, None):
        for sl in (0.6, 0.4):
            for mm in (5, 10, 20):
                for tr in (None, 0.3):
                    out.append(ExitRule(tp, sl, mm, tr))
    return out


def simulate(tok: Token, T: float, rules: list[ExitRule], size_sol: float = 0.1,
             latency_ms: int = 1500, fee: float = 0.0125, fixed_cost: float = 0.002) -> np.ndarray:
    """Net return (multiple - 1) for each exit rule, entering at T + latency."""
    tr = tok.tr
    t_entry = tok.t0 + T * 1000 + latency_ms
    i = int(np.searchsorted(tr[:, 0], t_entry, side="left")) if len(tr) else 0
    # entry state: last observed state at/before t_entry (we trade into it)
    if i > 0:
        e_vs, e_vt = tr[i - 1, 4], tr[i - 1, 5]
    else:
        e_vs, e_vt = tok.v_sol0, tok.v_tok0
    if curve.progress(e_vt) >= 0.999:
        return np.full(len(rules), np.nan)  # already graduated: not tradable on curve
    path = tr[i:]
    p_e = e_vs / e_vt
    out = np.empty(len(rules))
    if len(path):
        sp = (path[:, 4] / path[:, 5]) / p_e
        ts = path[:, 0]
        # vectorised round-trip net multiple at each later state
        f = curve.buy(e_vs, e_vt, size_sol, fee)
        k = path[:, 4] * path[:, 5]
        ex_vs = path[:, 4] + size_sol * (1 - fee)
        ex_vt = k / ex_vs
        nv_tok = ex_vt + f.tokens
        gross = ex_vs - (ex_vs * ex_vt) / nv_tok
        rt = (gross * (1 - fee) - fixed_cost) / size_sol
        peak = np.maximum.accumulate(sp)
    flat = (curve.sell(e_vs + size_sol * (1 - fee), (e_vs * e_vt) / (e_vs + size_sol * (1 - fee)),
                       curve.buy(e_vs, e_vt, size_sol, fee).tokens, fee).sol - fixed_cost) / size_sol
    mig = tok.migrated_t
    for r_i, r in enumerate(rules):
        if not len(path):
            out[r_i] = flat - 1
            continue
        t_end = t_entry + r.max_min * 60_000
        trig = np.zeros(len(sp), bool)
        if r.tp:
            trig |= sp >= r.tp
        if r.sl:
            trig |= sp <= r.sl
        if r.trail:
            trig |= (peak >= 1.5) & (sp <= peak * (1 - r.trail))
        trig |= ts >= t_end
        if mig is not None:
            trig |= ts >= mig
        hit = np.flatnonzero(trig)
        if len(hit):
            j = hit[0]
            # latency on exit: fill at first state >= trigger time + latency
            j2 = int(np.searchsorted(ts, ts[j] + latency_ms, side="left"))
            j2 = min(max(j2, j), len(ts) - 1)
            if ts[j] >= t_end and j > 0:
                j2 = j - 1  # time stop: sell into last state before deadline
            out[r_i] = rt[j2] - 1
        else:
            out[r_i] = rt[-1] - 1  # window ended: sell into the last observed state
    return out


# ---------------------------------------------------------------- builder
def build(toks: dict[str, Token], decision_secs=(30, 60, 120, 300), track_minutes: float = 30,
          size_sol: float = 0.1, latency_ms: int = 1500) -> tuple[pd.DataFrame, list[ExitRule]]:
    """One row per (token, T). Columns: features, meta, and r_<rule> outcome returns."""
    rules = exit_grid()
    order = sorted(toks.values(), key=lambda t: t.t0)
    track_ms = track_minutes * 60_000
    creator_launches: dict[str, int] = defaultdict(int)
    creator_winners: dict[str, int] = defaultdict(int)
    wallet_wins: dict[str, int] = defaultdict(int)
    wallet_tokens: dict[str, int] = defaultdict(int)
    closed_ptr = 0
    smart: set[str] = set()
    bots: set[str] = set()
    recent: list[int] = []
    rows = []
    for tok in order:
        # close tokens whose tracking window ended before this launch -> update history
        while closed_ptr < len(order) and order[closed_ptr].t0 + track_ms < tok.t0:
            c = order[closed_ptr]
            closed_ptr += 1
            win = _is_winner(c)
            creator_launches[c.creator] += 1
            if win:
                creator_winners[c.creator] += 1
            early = {w for w, row in zip(c.traders, c.tr) if row[0] <= c.t0 + 60_000 and row[1] == 1}
            for w in set(c.traders):
                wallet_tokens[w] += 1
                if wallet_tokens[w] >= 50:
                    bots.add(w)
            if win:
                for w in early:
                    wallet_wins[w] += 1
                    if wallet_wins[w] >= 2 and w != c.creator:
                        smart.add(w)
        recent = [x for x in recent if x > tok.t0 - 600_000]
        recent.append(tok.t0)
        ctx = dict(creator_launches=creator_launches, creator_winners=creator_winners,
                   smart_wallets=smart, bot_wallets=bots, launch_rate=len(recent))
        for T in decision_secs:
            f = features_at(tok, T, ctx)
            ret = simulate(tok, T, rules, size_sol=size_sol, latency_ms=latency_ms)
            row = {"mint": tok.mint, "t0": tok.t0, "T": T, **f,
                   "winner": float(_is_winner(tok)), "migrated": float(tok.migrated_t is not None)}
            for r, v in zip(rules, ret):
                row["r_" + r.name] = v
            rows.append(row)
    return pd.DataFrame(rows), rules


def _is_winner(tok: Token) -> bool:
    if tok.migrated_t is not None:
        return True
    if not len(tok.tr):
        return False
    return curve.progress(tok.tr[:, 5].min()) >= 0.5
