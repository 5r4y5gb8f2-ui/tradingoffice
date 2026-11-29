"""Command line entry points.

  python -m lab.cli record   --minutes 330 --out data/raw
  python -m lab.cli build    --raw data/raw --out data/dataset.parquet
  python -m lab.cli search   --dataset data/dataset.parquet --out reports/search.json
  python -m lab.cli paper    --dataset data/dataset.parquet [--rules reports/search.json]
  python -m lab.cli synth    --out data/synth/x.jsonl.gz [--noise]
"""
from __future__ import annotations

import argparse
import asyncio
import glob
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if math.isnan(f) or math.isinf(f) else round(f, 6)
    if isinstance(o, np.integer):
        return int(o)
    return o


def cmd_record(a):
    from .recorder import Recorder
    rec = Recorder(Path(a.out), a.minutes, a.track_minutes, fetch_meta=not a.no_meta,
                   extra_minutes=a.extra_minutes)
    print(json.dumps(asyncio.run(rec.run())))


def cmd_build(a):
    from .dataset import build, load_tokens
    files = sorted(glob.glob(str(Path(a.raw) / "**" / "*.jsonl.gz"), recursive=True))
    toks = load_tokens(files)
    print(f"{len(files)} files, {len(toks)} tokens")
    df, rules = build(toks, decision_secs=tuple(a.T), track_minutes=a.track_minutes,
                      size_sol=a.size, latency_ms=a.latency_ms)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(a.out)
    print(f"dataset rows={len(df)} -> {a.out}")
    summary(df)


def summary(df: pd.DataFrame):
    toks = df.drop_duplicates("mint")
    print(f"tokens={len(toks)}  winners(>=50% curve or migrated)={toks.winner.mean():.2%}  "
          f"migrated={toks.migrated.mean():.2%}")
    rcols = [c for c in df.columns if c.startswith("r_")]
    for T, g in df.groupby("T"):
        means = g[rcols].mean().sort_values(ascending=False)
        print(f"  T={T:>3}s  buy-everything best exit {means.index[0][2:]} mean={means.iloc[0]:+.3f}  "
              f"worst mean={means.iloc[-1]:+.3f}")


def cmd_search(a):
    from .search import search
    df = pd.read_parquet(a.dataset)
    rcols = [c for c in df.columns if c.startswith("r_")]
    feats = None
    if "dex" in df.columns:  # multi-launchpad dataset
        from .generic import GENERIC_FEATURES
        feats = GENERIC_FEATURES + [c for c in df.columns if c.startswith("dex_")]
    if a.placebo:
        # Placebo / permutation null: outcomes shuffled across tokens (within each T).
        # Any rule that "passes" here is proof the search overfits -> trust nothing.
        rng = np.random.default_rng(a.seed)
        for T, idx in df.groupby("T").groups.items():
            vals = df.loc[idx, rcols].to_numpy()
            df.loc[idx, rcols] = vals[rng.permutation(len(vals))]
    out = []
    for T in sorted(df["T"].unique()):
        out.append(search(df, rcols, int(T), min_n=a.min_n, max_pairs_conds=a.pair_conds, beam=a.beam,
                          features=feats))
    total = sum(o.get("hypotheses_tested", 0) for o in out)
    res = {"placebo": bool(a.placebo), "total_hypotheses_tested": total, "per_T": out}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(_clean(res), indent=1, ensure_ascii=False))
    print(f"total hypotheses tested: {total:,} -> {a.out}")
    for o in out:
        for f in o.get("finals", []):
            mark = "PASS" if f["test_pass"] else "fail"
            print(f"  [{mark}] T={o['T']} {f['rule']} | {f['exit']} | test n={f['test']['n']} "
                  f"mean={f['test']['mean']} base={f['test_baseline_all_tokens']['mean']}")


def cmd_paper(a):
    """Replay the agent pipeline over the dataset (decision at each T, fixed exit)."""
    from .agents import DecisionAgent, default_agents
    df = pd.read_parquet(a.dataset)
    rules = []
    if a.rules:
        for o in json.loads(Path(a.rules).read_text())["per_T"]:
            for f in o.get("finals", []):
                if f["test_pass"]:
                    rule = []
                    for part in f["rule"].split(" AND "):
                        k, op, v = part.split(" ")
                        rule.append((k, op, float(v)))
                    rules.append(rule)
    dec = DecisionAgent(default_agents(rules), threshold=a.threshold)
    col = "r_" + a.exit
    d = df[df["T"] == a.T].sort_values("t0")
    taken = []
    for _, row in d.iterrows():
        f = row.to_dict()
        r = dec.decide(f)
        if r.buy and np.isfinite(f[col]):
            taken.append(f[col])
    taken = np.array(taken)
    base = d[col].dropna().to_numpy()
    print(f"rules from search: {len(rules)}  T={a.T}s exit={a.exit}")
    print(f"agents bought {len(taken)}/{len(d)}  mean={taken.mean() if len(taken) else float('nan'):+.3f}  "
          f"win={((taken > 0).mean() if len(taken) else float('nan')):.2%}")
    print(f"buy-everything mean={base.mean():+.3f} win={(base > 0).mean():.2%}")


def cmd_record_pools(a):
    from .pools import PoolRecorder
    print(json.dumps(asyncio.run(PoolRecorder(Path(a.out), a.minutes, a.track_minutes).run())))


def cmd_build_pools(a):
    from .generic import build, load_pools
    files = sorted(glob.glob(str(Path(a.raw) / "**" / "*.jsonl.gz"), recursive=True))
    pools = load_pools(files)
    df, _ = build(pools, decision_secs=tuple(a.T), track_minutes=a.track_minutes)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(a.out)
    print(f"{len(files)} files, {len(pools)} pools, rows={len(df)} -> {a.out}")
    if len(df):
        print(df.drop_duplicates("pool")["dex"].value_counts().to_string())
        rc = [c for c in df.columns if c.startswith("r_")]
        for T, g in df.groupby("T"):
            m = g[rc].mean().sort_values()
            print(f"  T={T}s buy-everything best exit {m.index[-1][2:]} {m.iloc[-1]:+.3f} worst {m.iloc[0]:+.3f}")


def cmd_synth(a):
    from .synthetic import generate
    p = generate(Path(a.out), n_tokens=a.n, signal=not a.noise, seed=a.seed)
    print(p)


def main():
    ap = argparse.ArgumentParser(prog="lab")
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("record"); r.add_argument("--minutes", type=float, default=30)
    r.add_argument("--track-minutes", type=float, default=30); r.add_argument("--out", default="data/raw")
    r.add_argument("--no-meta", action="store_true"); r.add_argument("--extra-minutes", type=float, default=15)
    r.set_defaults(fn=cmd_record)
    b = sp.add_parser("build"); b.add_argument("--raw", default="data/raw")
    b.add_argument("--out", default="data/dataset.parquet")
    b.add_argument("--T", type=int, nargs="+", default=[30, 60, 120, 300])
    b.add_argument("--track-minutes", type=float, default=30); b.add_argument("--size", type=float, default=0.1)
    b.add_argument("--latency-ms", type=int, default=1500); b.set_defaults(fn=cmd_build)
    s = sp.add_parser("search"); s.add_argument("--dataset", default="data/dataset.parquet")
    s.add_argument("--out", default="reports/search.json"); s.add_argument("--min-n", type=int, default=30)
    s.add_argument("--pair-conds", type=int, default=400); s.add_argument("--beam", type=int, default=300)
    s.add_argument("--placebo", action="store_true"); s.add_argument("--seed", type=int, default=0)
    s.set_defaults(fn=cmd_search)
    p = sp.add_parser("paper"); p.add_argument("--dataset", default="data/dataset.parquet")
    p.add_argument("--rules"); p.add_argument("--T", type=int, default=60)
    p.add_argument("--exit", default="tp2.0_sl0.6_t10_trNone"); p.add_argument("--threshold", type=float, default=0.62)
    p.set_defaults(fn=cmd_paper)
    rp = sp.add_parser("record-pools"); rp.add_argument("--minutes", type=float, default=30)
    rp.add_argument("--track-minutes", type=float, default=30); rp.add_argument("--out", default="data/raw_pools")
    rp.set_defaults(fn=cmd_record_pools)
    bp = sp.add_parser("build-pools"); bp.add_argument("--raw", default="data/raw_pools")
    bp.add_argument("--out", default="data/pools.parquet"); bp.add_argument("--T", type=int, nargs="+", default=[60, 120, 300])
    bp.add_argument("--track-minutes", type=float, default=30); bp.set_defaults(fn=cmd_build_pools)
    y = sp.add_parser("synth"); y.add_argument("--out", default="data/synth/synth.jsonl.gz")
    y.add_argument("--n", type=int, default=3000); y.add_argument("--noise", action="store_true")
    y.add_argument("--seed", type=int, default=0); y.set_defaults(fn=cmd_synth)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
