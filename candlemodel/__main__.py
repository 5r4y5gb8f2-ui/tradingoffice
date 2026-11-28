"""Komut satiri.

  python -m candlemodel backtest --pairs EURUSD,USDCAD,CADJPY --tf H4
  python -m candlemodel backtest --tf all            # tum zaman dilimleri karsilastirma
  python -m candlemodel signal --pair EURUSD --tf H4 --balance 10000
  python -m candlemodel signal --pair EURUSD --csv eurusd_m15.csv --csv-offset 7
"""
from __future__ import annotations

import argparse
import os
from dataclasses import fields, replace

import pandas as pd

from .backtest import metrics, run, run_portfolio
from .config import HTF_MAP, Params
from .data import load_m1, load_ohlc_csv


def _params(a) -> Params:
    p = Params()
    over = {f.name: getattr(a, f.name) for f in fields(Params) if getattr(a, f.name, None) is not None}
    return replace(p, **over)


def cmd_backtest(a):
    p = _params(a)
    pairs = [x.strip().upper() for x in a.pairs.split(",")]
    tfs = list(HTF_MAP) if a.tf == "all" else [a.tf]
    os.makedirs("reports", exist_ok=True)
    summary = []
    for tf in tfs:
        htf = a.htf if a.tf != "all" else None
        allwf = []
        for pair in pairs:
            m1 = load_m1(pair)
            wf, _, _ = run(pair, tf, p, htf, m1)
            allwf.append(wf)
            ex, curve = run_portfolio(wf, p.risk_pct)
            mt = metrics(ex, curve)
            summary.append(dict(pair=pair, tf=tf, htf=htf or HTF_MAP[tf], **mt))
            print(f"{pair} {tf}/{htf or HTF_MAP[tf]}: {mt}")
        wf = pd.concat(allwf)
        ex, curve = run_portfolio(wf, p.risk_pct, max_open=p.max_open)
        mt = metrics(ex, curve)
        summary.append(dict(pair="PORTFOY", tf=tf, htf=htf or HTF_MAP[tf], **mt))
        print(f"PORTFOY {tf}: {mt}")
        if len(ex):
            ex = ex.copy()
            for col in ("signal_ns", "fill_ns", "end_ns"):
                ex[col.replace("_ns", "")] = pd.to_datetime(ex[col])
            ex["exit"] = ex["exit"].map({1: "TP", 2: "SL", 3: "SURE"})
            ex["year"] = ex["fill"].dt.year
            print(ex.groupby("year")["R"].agg(islem="count", ort_R="mean", toplam_R="sum").round(2).to_string())
            ex.drop(columns=[c for c in ex.columns if c.endswith("_ns")]).to_csv(f"reports/trades_{tf}.csv", index=False)
            curve.to_csv(f"reports/equity_{tf}.csv", header=["equity"])
    pd.DataFrame(summary).to_csv("reports/summary.csv", index=False)
    print("\nKayit: reports/summary.csv, reports/trades_<TF>.csv, reports/equity_<TF>.csv")


def cmd_signal(a):
    from .signal import current_signals
    p = _params(a)
    if a.csv:
        df = load_ohlc_csv(a.csv)
        df.index = df.index - pd.Timedelta(hours=a.csv_offset)  # broker saati -> EST
    else:
        df = load_m1(a.pair)
    cross = {"USDJPY": a.usdjpy} if a.usdjpy else {}
    if not cross and a.pair.upper().endswith("JPY") and not a.csv:
        try:  # USDJPY ~ USDCAD * CADJPY
            cross = {"USDJPY": float(load_m1("USDCAD")["c"].iloc[-1] * df["c"].iloc[-1])} if a.pair.upper() == "CADJPY" else {}
        except FileNotFoundError:
            pass
    print(current_signals(a.pair.upper(), a.tf, a.htf, p, df, a.balance, cross))


def cmd_reversals(a):
    from .reversals import analyze, compare, pattern_table
    pair = a.pair.upper()
    os.makedirs("reports", exist_ok=True)
    ev, base = analyze(load_m1(pair), pair, a.threshold)
    br = len(ev) / (len(ev) + len(base))
    print(f"{pair}: %{a.threshold} ve uzeri {len(ev)} donus, karsilastirma icin {len(base)} siradan dip/tepe "
          f"(temel donus orani %{br * 100:.2f})")
    pre = f"reports/{pair}_{a.threshold:g}pct"
    cols = ["time", "type", "price", "sonraki_hareket_pip", "sonraki_hareket_pct", "sure_saat", "sebepler"]
    ev[cols + [c for c in ev.columns if c not in cols]].to_csv(f"{pre}_donusler.csv", index=False)
    cmp = compare(ev, base)
    cmp.to_csv(f"{pre}_ozellikler.csv", index=False)
    print("\nSebep adaylari (lift = donuslerde siradan noktalara gore kac kat daha sik):")
    print(cmp.head(15).to_string(index=False))
    for tf in ("M15", "H1", "H4"):
        t = pattern_table(ev, base, tf)
        t.to_csv(f"{pre}_formasyon_{tf}.csv", index=False)
        print(f"\n{tf} donus mumu formasyonlari (ilk 8):")
        print(t.head(8).to_string(index=False))
    print(f"\nKayit: {pre}_donusler.csv, {pre}_ozellikler.csv, {pre}_formasyon_<TF>.csv")


def cmd_hypotheses(a):
    import numpy as np
    from .hypotheses import collect_touches, explain_reversals, hypotheses
    from .reversals import analyze
    pair = a.pair.upper()
    os.makedirs("reports", exist_ok=True)
    m1 = load_m1(pair)
    t = collect_touches(m1, target_pct=a.threshold, break_pct=a.break_pct)
    H, base = hypotheses(t, min_n=a.min_n)
    r = np.corrcoef(H["A_2023_24_pct"], H["B_2025_26_pct"])[0, 1]
    pre = f"reports/{pair}_{a.threshold:g}pct"
    H.sort_values("basari_pct", ascending=False).to_csv(f"{pre}_hipotezler.csv", index=False)
    ev, _ = analyze(m1, pair, a.threshold, baseline=False)
    ex = explain_reversals(ev, t)
    ex.to_csv(f"{pre}_donus_mum_sebepleri.csv", index=False)
    rw = a.break_pct / (a.break_pct + a.threshold) * 100
    print(f"{pair}: {len(t)} ilk temas. Basari = seviyeyi %{a.break_pct} kirmadan en az %{a.threshold} donus.")
    print(f"Ortalama basari %{base:.1f} (rastgele fiyatta beklenen ~%{rw:.1f}). {len(H)} hipotez; "
          f"2023-24 ile 2025-26 basari korelasyonu {r:+.2f} (gercek etki olsaydi belirgin pozitif olmaliydi).")
    print(f"{len(ex)} buyuk donusun {int((ex['sebep_sayisi'] > 0).sum())} tanesinde donus fiyatinda taze bir mum seviyesi vardi.")
    print(f"Kayit: {pre}_hipotezler.csv, {pre}_donus_mum_sebepleri.csv")


def cmd_sweep(a):
    from .config import HOLDOUT, PAIRS
    from .sweep import SweepParams, build_sweep_candidates, evaluate
    p = SweepParams(ltf=a.ltf, ref=a.ref, entry=a.entry, rr=a.rr, trend=a.trend, depth=a.depth)
    pairs = [x.strip().upper() for x in a.pairs.split(",")] if a.pairs != "all" else [x for x in PAIRS if x not in HOLDOUT]
    allc = []
    for pair in pairs:
        raw = "data/holdout" if pair in HOLDOUT else "data/raw"
        c = build_sweep_candidates(load_m1(pair, raw_dir=raw), pair, p)
        allc.append(c)
        print(pair, evaluate(c, p))
    print("PORTFOY:", evaluate(pd.concat(allc).reset_index(drop=True), p))


def main():
    ap = argparse.ArgumentParser(prog="candlemodel", description="Sadece OHLC ile trend yonlu limit-emir modeli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("backtest", "signal"):
        s = sub.add_parser(name)
        s.add_argument("--tf", default="H4", help="M15, M30, H1, H4, D1 (backtest icin 'all' da olur)")
        s.add_argument("--htf", default=None, help="trend zaman dilimi (varsayilan: config.HTF_MAP)")
        for f in fields(Params):
            typ = {bool: lambda x: x.lower() in ("1", "true", "evet", "yes")}.get(f.type if not isinstance(f.type, str) else eval(f.type), None)
            ftype = f.type if not isinstance(f.type, str) else eval(f.type)
            s.add_argument(f"--{f.name.replace('_', '-')}", dest=f.name, type=typ or ftype, default=None)
        if name == "backtest":
            s.add_argument("--pairs", default="EURUSD,USDCAD,CADJPY")
        else:
            s.add_argument("--pair", default="EURUSD")
            s.add_argument("--balance", type=float, default=10_000.0)
            s.add_argument("--csv", default=None, help="MT4/MT5'ten disa aktarilmis OHLC CSV (M1..H4)")
            s.add_argument("--csv-offset", type=float, default=7.0, help="CSV saati EST'den kac saat ileri (NY-kapanis broker: 7)")
            s.add_argument("--usdjpy", type=float, default=None, help="JPY kotasyonlu paritelerde lot hesabi icin")
    r = sub.add_parser("reversals", help="%X'lik donuslerin sebeplerini mumlarda arar")
    r.add_argument("--pair", default="EURUSD")
    r.add_argument("--threshold", type=float, default=0.5, help="donus buyuklugu (yuzde)")
    hy = sub.add_parser("hypotheses", help="'su mumun su seviyesine temas edince dondu' hipotezlerini test eder")
    hy.add_argument("--pair", default="EURUSD")
    hy.add_argument("--threshold", type=float, default=0.5, help="en az donus (yuzde)")
    hy.add_argument("--break-pct", dest="break_pct", type=float, default=0.2, help="seviye bu kadar kirilirsa basarisiz")
    hy.add_argument("--min-n", dest="min_n", type=int, default=60)
    sw = sub.add_parser("sweep", help="onceki gun/hafta tepe-dip avi kurali backtest")
    sw.add_argument("--pairs", default="all")
    sw.add_argument("--ltf", default="H4"); sw.add_argument("--ref", default="W1")
    sw.add_argument("--entry", default="xlow"); sw.add_argument("--rr", type=float, default=1.5)
    sw.add_argument("--trend", default="against"); sw.add_argument("--depth", type=float, default=0.3)
    a = ap.parse_args()
    {"backtest": cmd_backtest, "signal": cmd_signal, "reversals": cmd_reversals,
     "hypotheses": cmd_hypotheses, "sweep": cmd_sweep}[a.cmd](a)


if __name__ == "__main__":
    main()
