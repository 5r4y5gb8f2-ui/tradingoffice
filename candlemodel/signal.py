"""Guncel veriye gore bekleyen LIMIT emir onerisi + "gecmiste bu durumda ne oldu" istatistigi."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .backtest import accept_one_at_a_time, build_candidates, prepare, walk_forward
from .config import HTF_MAP, PAIRS, Params
from .patterns import CANDLE_NAMES, LTF_NAMES, POS_NAMES, RNG_NAMES, mirror_class, state_keys
from .simulate import CANCELLED, FILLED, M1, UNFILLED

TREND_TR = {1: "YUKSELEN (long ara)", -1: "DUSEN (short ara)", 0: "BELIRSIZ (islem yok)"}


def quote_to_usd(pair: str, price: float, cross: dict | None = None) -> float | None:
    """Fiyat farkinin 1 biriminin USD karsiligi (hesap USD)."""
    base, quote = pair[:3], pair[3:]
    if quote == "USD":
        return 1.0
    if base == "USD":
        return 1.0 / price
    cross = cross or {}
    if f"USD{quote}" in cross:
        return 1.0 / cross[f"USD{quote}"]
    return None


def _fmt(pair, x):
    return f"{x:.3f}" if PAIRS[pair].pip == 0.01 else f"{x:.5f}"


def current_signals(pair: str, tf: str = "H4", htf: str | None = None, p: Params | None = None,
                    m1_df=None, balance: float = 10_000.0, cross: dict | None = None) -> str:
    p = p or Params()
    htf = htf or HTF_MAP[tf]
    ltf, big, m1_df = prepare(pair, tf, htf, m1_df, p)
    m = M1.from_df(m1_df)
    cands = build_candidates(ltf, m, p, pair, tf)
    wf, table = walk_forward(cands, p)
    last_ns = int(m.t[-1]) + 60_000_000_000
    last_bar = ltf.iloc[-1]
    out = []
    out.append(f"=== {pair} {tf} (trend: {htf}) | son veri: {pd.Timestamp(last_ns)} EST ===")
    out.append(f"Buyuk TF ({htf}) trendi: {TREND_TR[int(last_bar['htf_trend'])]}")
    out.append(f"Kucuk TF ({tf}) yapisi : {TREND_TR[int(last_bar['ltf_trend'])].split(' ')[0]}")

    hist = wf[(wf["status"] == FILLED) & (wf["end_ns"] <= last_ns)]
    for d, name in [(1, "LONG"), (-1, "SHORT")]:
        h = hist[hist["dir"] == d]
        if len(h):
            out.append(f"Gecmis ({name}, bu parite/TF, trend yonunde): {len(h)} islem, "
                       f"%{(h['R'] > 0).mean() * 100:.0f} karla kapandi, ort. {h['R'].mean():+.2f} R "
                       f"(TP {int((h['exit'] == 1).sum())} / SL {int((h['exit'] == 2).sum())} / sure {int((h['exit'] == 3).sum())})")

    # Hala gecerli (dolmamis, iptal olmamis) emirler ve acik pozisyonlar
    acc = accept_one_at_a_time(wf)
    live = acc[((acc["status"] == UNFILLED) & (acc["end_ns"] > last_ns)) |
               ((acc["status"] == FILLED) & (acc["end_ns"] >= last_ns))]
    if live.empty:
        out.append("\nSu an gecerli kurulum YOK. Yeni H4 swing'i olusunca tekrar calistirin.")
        return "\n".join(out)
    spec = PAIRS[pair]
    for r in live.itertuples():
        d = int(r.dir)
        price = float(ltf["c"].iloc[-1])
        q = quote_to_usd(pair, price, cross)
        risk_usd = balance * p.risk_pct / 100
        units = risk_usd / ((abs(r.entry - r.sl) + spec.comm_pips * spec.pip) * q) if q else None
        kind = "BUY LIMIT" if d == 1 else "SELL LIMIT"
        state = "POZISYON ACIK (emir dolmus)" if r.status == FILLED else "BEKLEYEN EMIR"
        out.append(f"\n>>> {state}: {kind} {pair}")
        out.append(f"    Giris (limit): {_fmt(pair, r.entry)}")
        out.append(f"    Stop Loss    : {_fmt(pair, r.sl)}  ({abs(r.entry - r.sl) / spec.pip:.1f} pip)")
        out.append(f"    Take Profit  : {_fmt(pair, r.tp)}  ({abs(r.tp - r.entry) / spec.pip:.1f} pip, RR {p.rr})")
        if units:
            out.append(f"    Lot          : {units / 100_000:.2f}  (bakiye {balance:,.0f} USD, risk %{p.risk_pct} = {risk_usd:,.0f} USD)")
        else:
            out.append(f"    Lot          : --usdjpy gibi capraz kur verin (risk {risk_usd:,.0f} USD)")
        if r.status != FILLED:
            out.append(f"    Gecerlilik   : {pd.Timestamp(int(r.end_ns))} EST'ye kadar (dolmazsa iptal). "
                       f"Fiyat once TP seviyesine giderse emri iptal edin.")
        bar = int(r.bar)
        c1, c0 = ltf["cls"].iloc[bar - 1], ltf["cls"].iloc[bar]
        pos_b = int(r.pos_b) if d == 1 else 2 - int(r.pos_b)
        out.append(f"    Mum durumu   : onceki {CANDLE_NAMES[int(c1)]}, son {CANDLE_NAMES[int(c0)]}, "
                   f"{POS_NAMES[pos_b]}, {RNG_NAMES[int(r.rel_b)]}, {LTF_NAMES[int(r.ltf_al)]}")
        out.append(f"    Formasyon gecmisi: bu durumda {int(r.n_hist)} gecmis islem; tahmini kazanma "
                   f"%{r.p_win * 100:.0f}, beklenen {r.ev:+.2f} R (kucuk orneklem -> genel ortalamaya cekildi). "
                   f"Not: formasyon istatistigi testlerde ornek-disi tahmin gucu gostermedi, bilgi amaclidir.")
    return "\n".join(out)
