"""Daily walk-forward retraining.

Every day: rebuild the dataset from ALL recordings, train/validate on every day
before the newest 24 hours, and test once on the newest 24 hours (data the
search has never seen). Rules that pass are appended to reports/rules_history.json;
a rule is promoted to reports/rules.json (what StrategyAgent loads) only after it
has passed on at least `promote_after` different test days.
"""
from __future__ import annotations

import glob
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .cli import _clean
from .search import search

DAY_MS = 24 * 3600 * 1000


def daily_splitter(test_hours: float = 24, valid_frac: float = 0.25, embargo_ms: int = 30 * 60_000):
    def split(d: pd.DataFrame):
        end = d["t0"].max()
        test_start = end - test_hours * 3600 * 1000
        hist = d[d.t0 < test_start - embargo_ms]
        te = d[d.t0 >= test_start]
        if not len(hist):
            return hist, hist, te
        cut = hist["t0"].quantile(1 - valid_frac)
        tr = hist[hist.t0 < cut - embargo_ms]
        va = hist[hist.t0 >= cut]
        return tr, va, te
    return split


def run(dataset: pd.DataFrame, label: str, out_dir: Path, features=None, test_hours: float = 24,
        promote_after: int = 2) -> dict:
    rcols = [c for c in dataset.columns if c.startswith("r_")]
    sp = daily_splitter(test_hours)
    res, plc = [], []
    rng = np.random.default_rng(int(time.time()) % 2**31)
    shuffled = dataset.copy()
    for T, idx in shuffled.groupby("T").groups.items():
        v = shuffled.loc[idx, rcols].to_numpy()
        shuffled.loc[idx, rcols] = v[rng.permutation(len(v))]
    for T in sorted(dataset["T"].unique()):
        res.append(search(dataset, rcols, int(T), features=features, splitter=sp))
        plc.append(search(shuffled, rcols, int(T), features=features, splitter=sp))
    day = time.strftime("%Y-%m-%d", time.gmtime())
    rep = {"date": day, "label": label, "tokens": int(dataset["mint"].nunique()),
           "span_hours": float((dataset.t0.max() - dataset.t0.min()) / 3.6e6),
           "total_hypotheses_tested": int(sum(r.get("hypotheses_tested", 0) for r in res + plc)),
           "placebo_test_passes": int(sum(sum(f["test_pass"] for f in r.get("finals", [])) for r in plc)),
           "per_T": res}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{day}_{label}.json").write_text(json.dumps(_clean(rep), indent=1, ensure_ascii=False))
    # rule history + promotion
    hist_p = out_dir.parent / f"rules_history_{label}.json"
    hist = json.loads(hist_p.read_text()) if hist_p.exists() else []
    for r in res:
        for f in r.get("finals", []):
            if f["test_pass"] and rep["placebo_test_passes"] == 0:
                hist.append({"date": day, "T": r["T"], "rule": f["rule"], "exit": f["exit"],
                             "test": f["test"], "baseline": f["test_baseline_all_tokens"]})
    hist_p.write_text(json.dumps(_clean(hist), indent=1, ensure_ascii=False))
    days: dict = {}
    for h in hist:
        days.setdefault((h["T"], h["rule"], h["exit"]), set()).add(h["date"])
    promoted = [{"T": k[0], "rule": k[1], "exit": k[2], "days": sorted(v)}
                for k, v in days.items() if len(v) >= promote_after]
    (out_dir.parent / f"rules_{label}.json").write_text(json.dumps(promoted, indent=1, ensure_ascii=False))
    rep["promoted_rules"] = promoted
    write_md(rep, out_dir / f"{day}_{label}.md")
    return rep


def write_md(rep: dict, path: Path) -> None:
    L = [f"# Günlük rapor {rep['date']} ({rep['label']})", "",
         f"- Token sayısı: {rep['tokens']}, kapsanan süre: {rep['span_hours']:.1f} saat",
         f"- Denenen hipotez (gerçek + plasebo): {rep['total_hypotheses_tested']:,}",
         f"- Plasebo testinde geçen kural: **{rep['placebo_test_passes']}** (0 olmalı)",
         f"- Kalıcı kurallar (≥2 farklı günde test geçmiş): {len(rep.get('promoted_rules', []))}", ""]
    for r in rep["per_T"]:
        if "error" in r:
            L.append(f"## T={r['T']} sn: {r['error']}")
            continue
        L += [f"## Karar anı T={r['T']} sn",
              f"eğitim/doğrulama/test satırı: {r['rows']}, test edilen: {r['hypotheses_tested']:,}, "
              f"FDR sonrası: {r['fdr_survivors']:,}, doğrulamayı geçen: {r['valid_survivors']}", ""]
        for f in r.get("finals", []):
            te, b = f["test"], f["test_baseline_all_tokens"]
            mark = "GEÇTİ" if f["test_pass"] else "kaldı"
            L.append(f"- [{mark}] `{f['rule']}` | çıkış {f['exit']} | test n={te['n']} ort={_p(te['mean'])} "
                     f"medyan={_p(te['median'])} kazanma={_p(te['win'])} | hepsini al={_p(b['mean'])} "
                     f"| p={f.get('test_p_lift', float('nan')):.4f}")
        L.append("")
    path.write_text("\n".join(L), encoding="utf-8")


def _p(x):
    return "—" if x is None or x != x else f"{x * 100:+.1f}%"


def main():
    import argparse
    from .dataset import build, load_tokens
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--raw-pools", default="data/raw_pools")
    ap.add_argument("--out", default="reports/daily")
    ap.add_argument("--test-hours", type=float, default=24)
    a = ap.parse_args()
    files = sorted(glob.glob(str(Path(a.raw) / "*.jsonl.gz")))
    toks = load_tokens(files)
    df, _ = build(toks)
    print("pump.fun tokens", df["mint"].nunique())
    if len(df):
        run(df, "pumpfun", Path(a.out), test_hours=a.test_hours)
    pf = sorted(glob.glob(str(Path(a.raw_pools) / "*.jsonl.gz")))
    if pf:
        from .generic import GENERIC_FEATURES, build as gbuild, load_pools
        gdf, _ = gbuild(load_pools(pf))
        print("launchpad pools", gdf["pool"].nunique() if len(gdf) else 0)
        if len(gdf):
            feats = GENERIC_FEATURES + [c for c in gdf.columns if c.startswith("dex_")]
            run(gdf, "launchpads", Path(a.out), features=feats, test_hours=a.test_hours)


if __name__ == "__main__":
    main()
