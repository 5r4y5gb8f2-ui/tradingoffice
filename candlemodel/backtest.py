"""Aday islemleri uretir, M1 ile simule eder, gecmise dayali (walk-forward) karar verir ve %risk ile backtest yapar.

Ileriye bakma yoktur:
  * Trend, sinyal mumunun kapanisinda KAPANMIS son buyuk TF mumundan gelir.
  * Olasilik tablosu yalnizca, karar anindan ONCE sonuclanmis islemlerden ogrenir.
"""
from __future__ import annotations

import heapq
from dataclasses import asdict

import numpy as np
import pandas as pd

from .config import HTF_MAP, PAIRS, TF_MINUTES, Params
from .data import load_m1, ns, resample
from .patterns import (ProbTable, bucket_pos, bucket_rel, features, mirror_class, state_keys)
from .setups import SETUPS
from .simulate import FILLED, M1, simulate_order
from .structure import align_htf, bos_trend

NS_MIN = 60_000_000_000


def prepare(pair: str, tf: str, htf: str | None = None, m1_df=None, params: Params | None = None):
    """Kucuk ve buyuk TF mumlarini, trendi ve ozellikleri hazirlar."""
    p = params or Params()
    htf = htf or HTF_MAP[tf]
    m1_df = load_m1(pair) if m1_df is None else m1_df
    ltf = resample(m1_df, tf)
    big = resample(m1_df, htf)
    o, h, l, c = (ltf[x].to_numpy() for x in "ohlc")
    htr, _, _ = bos_trend(big["h"].to_numpy(), big["l"].to_numpy(), big["c"].to_numpy(), p.swing_k)
    ltf_close = ns(ltf["close_time"])
    big_close = ns(big["close_time"])
    ltf["htf_trend"], _ = align_htf(ltf_close, big_close, htr)
    ltr, _, _ = bos_trend(h, l, c, p.swing_k)
    ltf["ltf_trend"] = ltr
    f = features(o, h, l, c, ltr)
    for k, v in f.items():
        ltf[k] = v
    ltf.attrs.update(pair=pair, tf=tf, htf=htf)
    return ltf, big, m1_df


def bars_ahead_ns(close_ns: np.ndarray, t: int, k: int, tf_ns: int) -> int:
    """t mumunun kapanisindan k MUM sonrasinin kapanis zamani (hafta sonlari sayilmaz).

    Gelecek mumlar veride yoksa (canli kullanim) hafta sonunu atlayarak tahmin edilir.
    """
    if t + k < len(close_ns):
        return int(close_ns[t + k])
    x = pd.Timestamp(int(close_ns[-1]))
    for _ in range(t + k - (len(close_ns) - 1)):
        x += pd.Timedelta(tf_ns)
        if x.weekday() == 4 and x.hour >= 17 or x.weekday() == 5 or (x.weekday() == 6 and x.hour < 17):
            # Cuma 17:00 - Pazar 17:00 EST piyasa kapali
            days = (6 - x.weekday()) % 7
            x = (x + pd.Timedelta(days=days)).normalize() + pd.Timedelta(hours=17) + pd.Timedelta(tf_ns)
    return int(x.value)


def build_candidates(ltf: pd.DataFrame, m1: M1, p: Params, pair: str, tf: str,
                     both_directions: bool = False) -> pd.DataFrame:
    """Trend yonundeki her mum icin standart limit emir kurulumu olusturur ve sonucunu simule eder.

    both_directions=True sadece arastirma icindir (trendin gercekten ise yarayip yaramadigini olcmek).
    """
    spec = PAIRS[pair]
    spread = spec.spread_pips * spec.pip
    comm = spec.comm_pips * spec.pip
    buf = p.sl_buffer_pips * spec.pip
    tfm = TF_MINUTES[tf] * NS_MIN

    o, h, l, c = (ltf[x].to_numpy() for x in "ohlc")
    close_ns = ns(ltf["close_time"])
    htr = ltf["htf_trend"].to_numpy()
    ltr = ltf["ltf_trend"].to_numpy()
    cls = ltf["cls"].to_numpy()
    avg_r = ltf["avg_r"].to_numpy()
    pos = ltf["pos"].to_numpy()
    rel = ltf["rel"].to_numpy()
    if both_directions:
        allowed = lambda t: (1, -1)
    else:
        allowed = lambda t: (int(htr[t]),) if htr[t] != 0 else ()
    rows = []
    for t, d, entry, sl, tp, exp_bars in SETUPS[p.setup](o, h, l, c, htr, ltr, avg_r, p, spread, buf, allowed):
        if np.isnan(avg_r[t]):
            continue
        risk = (entry - sl) * d
        if risk <= 0 or risk < p.min_risk_atr * avg_r[t] or risk < p.min_risk_cost_mult * (spread + comm):
            continue
        if d == 1:
            c1, c0 = cls[t - 1], cls[t]
            pb = pos[t]
        else:
            c1, c0 = mirror_class(cls[t - 1]), mirror_class(cls[t])
            pb = 1.0 - pos[t]
        st, r, fill_ns, end_ns, kind, fill, ex = simulate_order(
            m1, close_ns[t], bars_ahead_ns(close_ns, t, exp_bars, tfm),
            bars_ahead_ns(close_ns, t, p.max_hold_bars, tfm) - close_ns[t],
            d, entry, sl, tp, spread, comm)
        rows.append((t, close_ns[t], d, entry, sl, tp, risk, int(c1), int(c0),
                     int(bucket_pos(np.array([pb]))[0]), int(bucket_rel(np.array([rel[t]]))[0]),
                     int(ltr[t] * d), int(htr[t] * d), st, r, fill_ns, end_ns, kind))
    cols = ["bar", "signal_ns", "dir", "entry", "sl", "tp", "risk", "c1", "c0", "pos_b", "rel_b",
            "ltf_al", "htf_al", "status", "R", "fill_ns", "end_ns", "exit"]
    return pd.DataFrame(rows, columns=cols)


def walk_forward(cands: pd.DataFrame, p: Params) -> pd.DataFrame:
    """Her aday icin, yalnizca o ana kadar SONUCLANMIS gecmis adaylardan ogrenerek karar verir."""
    table = ProbTable(p.prior_strength)
    pending = []  # (end_ns, idx)
    ev_out = np.zeros(len(cands)); pw_out = np.zeros(len(cands)); n_out = np.zeros(len(cands), int)
    n1_out = np.zeros(len(cands), int)
    keys_all = [state_keys(r.dir, r.c1, r.c0, r.pos_b, r.rel_b, r.ltf_al) for r in cands.itertuples()]
    sig = cands["signal_ns"].to_numpy(); end = cands["end_ns"].to_numpy()
    st = cands["status"].to_numpy(); R = cands["R"].to_numpy()
    for i in range(len(cands)):
        while pending and pending[0][0] <= sig[i]:
            _, j = heapq.heappop(pending)
            if st[j] == FILLED:
                table.add(keys_all[j], R[j], R[j] > 0)
        ev, pw, n, ns = table.estimate(keys_all[i])
        ev_out[i], pw_out[i], n_out[i], n1_out[i] = ev, pw, n, ns[1]
        heapq.heappush(pending, (end[i], i))
    out = cands.copy()
    out["ev"], out["p_win"], out["n_hist"], out["n_hist_l1"] = ev_out, pw_out, n_out, n1_out
    if p.use_pattern_filter:
        out["take"] = (out["ev"] > p.min_edge_r) & (out["n_hist_l1"] >= p.min_samples)
    else:
        out["take"] = True
    return out, table


def accept_one_at_a_time(trades: pd.DataFrame, max_open: int | None = None) -> pd.DataFrame:
    """Kurallar: ayni paritede ayni anda tek bekleyen emir ya da tek acik pozisyon;
    portfoyde ayni anda en fazla `max_open` emir/pozisyon (toplam risk siniri)."""
    keep = []
    busy_until = {}
    t = trades[trades["take"]].sort_values("signal_ns", kind="stable")
    for idx, r in zip(t.index, t.itertuples()):
        key = getattr(r, "pair", "X")
        if busy_until.get(key, -1) > r.signal_ns:
            continue
        if max_open is not None and sum(v > r.signal_ns for v in busy_until.values()) >= max_open:
            continue
        busy_until[key] = r.end_ns
        keep.append(idx)
    return t.loc[keep]


def run_portfolio(trades: pd.DataFrame, risk_pct: float, start_equity: float = 10_000.0,
                  max_open: int | None = None):
    """Sadece 'take' olanlar; ayni paritede tek emir/pozisyon, portfoyde en fazla max_open. Bilesik %risk."""
    acc = accept_one_at_a_time(trades.reset_index(drop=True), max_open)
    ex = acc[acc["status"] == FILLED].reset_index(drop=True)
    if ex.empty:
        return ex, pd.Series(dtype=float)
    # bilesik: risk, dolum anindaki sermayeye gore; sonuc cikis aninda yansir
    events = sorted([(x.fill_ns, 0, i) for i, x in enumerate(ex.itertuples())] +
                    [(x.end_ns, 1, i) for i, x in enumerate(ex.itertuples())])
    eq = start_equity
    stake = {}
    curve_t, curve_v = [], []
    Rs = ex["R"].to_numpy()
    for tns, typ, i in events:
        if typ == 0:
            stake[i] = eq * risk_pct / 100.0
        else:
            eq += stake.pop(i) * Rs[i]
            curve_t.append(tns); curve_v.append(eq)
    curve = pd.Series(curve_v, index=pd.to_datetime(curve_t))
    return ex, curve


def metrics(ex: pd.DataFrame, curve: pd.Series, start_equity=10_000.0) -> dict:
    if ex is None or len(ex) == 0:
        return dict(trades=0)
    R = ex["R"].to_numpy()
    wins = R[R > 0].sum(); losses = -R[R < 0].sum()
    peak = curve.cummax()
    dd = ((curve - peak) / peak).min() * 100
    days = (curve.index[-1] - pd.to_datetime(ex["fill_ns"].min())).days or 1
    total = (curve.iloc[-1] / start_equity - 1) * 100
    cagr = ((curve.iloc[-1] / start_equity) ** (365.25 / days) - 1) * 100
    weeks = max(days / 7, 1)
    return dict(trades=len(R), per_week=round(len(R) / weeks, 2), win_rate=round((R > 0).mean() * 100, 1), avg_R=round(R.mean(), 3),
                total_R=round(R.sum(), 1), profit_factor=round(wins / losses, 2) if losses else np.inf,
                return_pct=round(total, 1), cagr_pct=round(cagr, 1), max_dd_pct=round(dd, 1),
                tp=int((ex["exit"] == 1).sum()), sl=int((ex["exit"] == 2).sum()),
                timeout=int((ex["exit"] == 3).sum()))


def run(pair: str, tf: str, p: Params | None = None, htf: str | None = None, m1_df=None, verbose=False):
    p = p or Params()
    ltf, big, m1_df = prepare(pair, tf, htf, m1_df, p)
    m = M1.from_df(m1_df)
    cands = build_candidates(ltf, m, p, pair, tf)
    wf, table = walk_forward(cands, p)
    wf["pair"] = pair
    wf["tf"] = tf
    return wf, table, ltf
