"""Onceki gun tepe/dip avi (liquidity sweep) - GERCEK ZAMANLI kural. Sadece OHLC.

SHORT (long tamamen aynalanir):
  1) Gun icinde fiyat ONCEKI GUNUN TEPESINI (PDH) asar.
  2) Asim kucuktur: o ana kadarki en yuksek nokta PDH'yi en fazla `depth` x (ortalama gunluk mum boyu)
     gecmistir. Daha fazla gecerse bu bir av degil kirilimdir -> o gun icin kurulum iptal.
  3) Avin ucu, son ONAYLI %0.5'lik ZigZag tepesinin de ustundedir (yeni uc yapilmis).
  4) Ucu yapan H1 mumundan hemen SONRAKI H1 mumu, uc mumunun LOW'unun altinda kapanir (onay).
  -> O H1 mumu kapaninca SELL LIMIT:
       giris  : `entry` = "xlow"  -> uc mumunun low'u (kirilan seviyeye geri test)
                          "pdh"   -> onceki gunun tepesi (fiyatin ustundeyse)
                          "mid"   -> onay mumunun orta noktasi
       SL     : avin ucu + tampon (mum high'i)
       TP     : giris - rr x risk
Her gun her yon icin en fazla bir kurulum.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .backtest import NS_MIN, accept_one_at_a_time, bars_ahead_ns, metrics, run_portfolio
from .config import PAIRS
from .data import ns, resample
from .patterns import rolling_avg_range
from .reversals import zigzag
from .simulate import M1, simulate_order
from .structure import align_htf, bos_trend


@dataclass
class SweepParams:
    depth: float = 0.3          # PDH/PDL en fazla ADR*depth kadar asilabilir
    zz_pct: float = 0.5         # ZigZag esigi (yuzde)
    entry: str = "xlow"         # xlow | pdh | mid
    rr: float = 2.0
    sl_buffer_pips: float = 1.0
    expiry_bars: int = 6        # limit emir kac H1 mumu gecerli
    max_hold_bars: int = 72     # en fazla kac H1 mumu tasinir
    trend: str = "any"          # any | with (sadece D1 trend yonunde) | against
    risk_pct: float = 1.0
    max_open: int = 6
    ltf: str = "H1"             # onay mumunun zaman dilimi
    ref: str = "D1"             # avlanan seviyenin zaman dilimi (D1: onceki gun, W1: onceki hafta); trend de buradan


def _confirmed_zz(m1: pd.DataFrame, pct: float):
    t = ns(m1.index)
    zz = zigzag(m1["h"].to_numpy(), m1["l"].to_numpy(), pct)
    tops = [(int(t[ci]), p) for i, k, p, ci in zz if k == 1]
    dips = [(int(t[ci]), p) for i, k, p, ci in zz if k == -1]
    return (np.array([x[0] for x in tops], np.int64), np.array([x[1] for x in tops]),
            np.array([x[0] for x in dips], np.int64), np.array([x[1] for x in dips]))


def build_sweep_candidates(m1_df: pd.DataFrame, pair: str, p: SweepParams) -> pd.DataFrame:
    spec = PAIRS[pair]
    spread, comm, buf = spec.spread_pips * spec.pip, spec.comm_pips * spec.pip, p.sl_buffer_pips * spec.pip
    h1 = resample(m1_df, p.ltf)
    d1 = resample(m1_df, p.ref)
    o, h, l, c = (h1[x].to_numpy() for x in "ohlc")
    h1_open, h1_close = ns(h1.index), ns(h1["close_time"])
    d_open, d_close = ns(d1.index), ns(d1["close_time"])
    dh, dl = d1["h"].to_numpy(), d1["l"].to_numpy()
    adr = rolling_avg_range(dh, dl)
    dtr, _, _ = bos_trend(dh, dl, d1["c"].to_numpy(), 3)
    trend_at, _ = align_htf(h1_close, d_close, dtr)
    day = np.searchsorted(d_open, h1_open, side="right") - 1
    top_t, top_p, dip_t, dip_p = _confirmed_zz(m1_df, p.zz_pct)
    m = M1.from_df(m1_df)
    from .config import TF_MINUTES
    tf_ns = TF_MINUTES[p.ltf] * NS_MIN

    rows = []
    cur_day = -1
    st = {}
    for i in range(1, len(c)):
        d = int(day[i])
        if d < 1 or np.isnan(adr[d]):
            continue
        if d != cur_day:
            cur_day = d
            st = {1: dict(ext=-np.inf, ext_i=-1, dead=False, done=False),
                  -1: dict(ext=np.inf, ext_i=-1, dead=False, done=False)}
        pdh, pdl, a = dh[d - 1], dl[d - 1], adr[d]
        # --- SHORT: PDH avi ---
        s = st[1]
        if h[i] > pdh and not s["dead"]:
            if h[i] > s["ext"]:
                s["ext"], s["ext_i"] = h[i], i
            if s["ext"] - pdh > p.depth * a:
                s["dead"] = True
        # --- LONG: PDL avi ---
        b = st[-1]
        if l[i] < pdl and not b["dead"]:
            if l[i] < b["ext"]:
                b["ext"], b["ext_i"] = l[i], i
            if pdl - b["ext"] > p.depth * a:
                b["dead"] = True

        for side, x in ((1, s), (-1, b)):
            if x["dead"] or x["done"] or x["ext_i"] != i - 1:
                continue
            j = i - 1
            if side == 1 and not (c[i] < l[j]):
                continue
            if side == -1 and not (c[i] > h[j]):
                continue
            # yeni ZigZag ucu: avin ucu, su ana kadar ONAYLANMIS son ZigZag tepesinin/dibinin otesinde mi?
            if side == 1:
                k = np.searchsorted(top_t, h1_close[i], "right") - 1
                if k < 0 or not (x["ext"] > top_p[k]):
                    continue
            else:
                k = np.searchsorted(dip_t, h1_close[i], "right") - 1
                if k < 0 or not (x["ext"] < dip_p[k]):
                    continue
            tr = int(trend_at[i])
            d_dir = -side  # short -> -1
            if p.trend == "with" and tr != d_dir:
                continue
            if p.trend == "against" and tr != -d_dir:
                continue
            x["done"] = True
            if side == 1:
                sl = x["ext"] + buf + spread
                if p.entry == "xlow":
                    entry = l[j]
                elif p.entry == "pdh":
                    entry = pdh
                else:
                    entry = (h[i] + l[i]) / 2
                if entry <= c[i] + spread * 0:  # sell limit piyasanin ustunde olmali
                    continue
            else:
                sl = x["ext"] - buf
                if p.entry == "xlow":
                    entry = h[j] + spread
                elif p.entry == "pdh":
                    entry = pdl + spread
                else:
                    entry = (h[i] + l[i]) / 2 + spread
                if entry >= c[i] + spread:  # buy limit (ASK) piyasanin altinda olmali
                    continue
            risk = abs(entry - sl)
            if risk <= 3 * (spread + comm) or (sl - entry) * side <= 0:
                continue
            tp = entry - side * p.rr * risk
            stt, r, fill_ns, end_ns, kind, fill, ex = simulate_order(
                m, int(h1_close[i]), bars_ahead_ns(h1_close, i, p.expiry_bars, tf_ns),
                bars_ahead_ns(h1_close, i, p.max_hold_bars, tf_ns) - int(h1_close[i]),
                d_dir, entry, sl, tp, spread, comm)
            rows.append(dict(pair=pair, signal_ns=int(h1_close[i]), dir=d_dir, entry=entry, sl=sl, tp=tp,
                             risk_pips=risk / spec.pip, ext=x["ext"], level=pdh if side == 1 else pdl,
                             d1_trend=tr, status=stt, R=r, fill_ns=fill_ns, end_ns=end_ns, exit=kind,
                             take=True))
    return pd.DataFrame(rows)


def evaluate(cands: pd.DataFrame, p: SweepParams, split="2025-01-01"):
    if cands.empty:
        return dict(trades=0)
    ex, curve = run_portfolio(cands, p.risk_pct, max_open=p.max_open)
    mt = metrics(ex, curve)
    if len(ex):
        cut = pd.Timestamp(split).value
        mt["R_2023_24"] = round(ex[ex.signal_ns < cut]["R"].mean(), 3)
        mt["R_2025_26"] = round(ex[ex.signal_ns >= cut]["R"].mean(), 3)
        mt["signals"] = len(cands)
        mt["fill_rate"] = round((cands["status"] == 1).mean(), 2)
    return mt
