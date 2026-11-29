"""Massive hypothesis generation + honest out-of-sample testing.

A hypothesis = (decision time T, conjunction of 1..3 feature conditions, exit rule).
Example: "at T=60s, uniq_buyers >= 25 AND top10_share <= 0.30 AND dev_sold_any == 0,
exit tp2.0 / sl0.6 / 10 min".

Pipeline (per T):
  1. chronological split train | valid | test with an embargo gap
  2. thresholds come from TRAIN quantiles only
  3. score every single condition x every exit rule on TRAIN (matrix product)
  4. score every pair of conditions; beam-extend best pairs to triples
  5. Benjamini-Hochberg FDR over ALL tests run; robustness: result must survive
     dropping the best trades (memecoin returns are extremely fat-tailed)
  6. survivors are ranked on VALID; the top few are scored ONCE on TEST
Only TEST numbers are evidence. Everything else is search.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

from .dataset import FEATURES

QUANTILES = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)


@dataclass
class Cond:
    feat: str
    op: str   # '>=' | '<=' | '=='
    thr: float

    def __str__(self) -> str:
        return f"{self.feat} {self.op} {self.thr:.4g}"

    def mask(self, df: pd.DataFrame) -> np.ndarray:
        x = df[self.feat].to_numpy(dtype=float)
        with np.errstate(invalid="ignore"):
            if self.op == ">=":
                return x >= self.thr
            if self.op == "<=":
                return x <= self.thr
            return x == self.thr


def make_conditions(train: pd.DataFrame, features=FEATURES) -> list[Cond]:
    conds: list[Cond] = []
    for f in features:
        x = train[f].to_numpy(dtype=float)
        x = x[np.isfinite(x)]
        if len(x) < 20 or np.nanstd(x) == 0:
            continue
        uniq = np.unique(x)
        if len(uniq) <= 2:
            for v in uniq:
                conds.append(Cond(f, "==", float(v)))
            continue
        seen = set()
        for q in QUANTILES:
            thr = float(np.quantile(x, q))
            if thr in seen:
                continue
            seen.add(thr)
            conds.append(Cond(f, ">=", thr))
            conds.append(Cond(f, "<=", thr))
    # drop near-trivial conditions (true for almost all / almost no rows)
    xs = {f: train[f].to_numpy(dtype=float) for f in {c.feat for c in conds}}
    out = []
    for c in conds:
        with np.errstate(invalid="ignore"):
            x = xs[c.feat]
            m = x >= c.thr if c.op == ">=" else x <= c.thr if c.op == "<=" else x == c.thr
        if 0.01 <= m.mean() <= 0.97:
            out.append(c)
    return out


def chrono_split(df: pd.DataFrame, frac=(0.6, 0.2, 0.2), embargo_ms: int = 30 * 60_000):
    t = np.sort(df["t0"].unique())
    a = t[int(len(t) * frac[0])]
    b = t[int(len(t) * (frac[0] + frac[1]))]
    tr = df[df.t0 < a - embargo_ms]
    va = df[(df.t0 >= a) & (df.t0 < b - embargo_ms)]
    te = df[df.t0 >= b]
    return tr, va, te


def _score(Mf: np.ndarray, R: np.ndarray, R2: np.ndarray, Vf: np.ndarray):
    """Vectorised mean / t-stat for masks Mf (P,N) over returns R (N,E)."""
    n = Mf @ Vf                       # (P,E) count of valid returns
    s = Mf @ R                        # sums
    ss = Mf @ R2                      # sums of squares
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = s / n
        var = (ss - n * mean ** 2) / (n - 1)
        t = mean / np.sqrt(var / n)
    return n, mean, t


def search(df: pd.DataFrame, exit_cols: list[str], T: int, min_n: int = 30,
           beam: int = 300, max_pairs_conds: int = 400, fdr_q: float = 0.05,
           top_valid: int = 10, verbose: bool = True, t_keep: float = 2.5,
           max_eval: int = 3000, features=None, splitter=None) -> dict:
    # t_keep only prunes bookkeeping: with >=1e4 tests BH can never pass t<2.5 anyway
    d = df[df["T"] == T].sort_values("t0")
    d = d[np.isfinite(d[exit_cols].to_numpy(float)).any(axis=1)]
    tr, va, te = (splitter or chrono_split)(d)
    if len(tr) < 5 * min_n:
        return {"T": T, "error": f"not enough data (train={len(tr)})"}
    conds = make_conditions(tr, features or FEATURES)
    E = len(exit_cols)

    def prep(x):
        R = x[exit_cols].to_numpy(float)
        V = np.isfinite(R).astype(np.float32)
        R0 = np.nan_to_num(R, nan=0.0).astype(np.float32)
        return R0, (R0 ** 2).astype(np.float32), V

    # Null hypothesis = "the filter is no better than buying every token" -> demean per exit
    # on TRAIN. (Absolute profitability is checked separately on valid/test.)
    base_mu = np.nanmean(tr[exit_cols].to_numpy(float), axis=0)
    Rtr, R2tr, Vtr = prep(tr)
    Rtr = (Rtr - base_mu[None, :] * Vtr).astype(np.float32)
    R2tr = (Rtr ** 2).astype(np.float32)
    Ctr = np.stack([c.mask(tr) for c in conds]).astype(np.float32)   # (P,N)

    Cva = np.stack([c.mask(va) for c in conds]) if len(va) else np.zeros((len(conds), 0), bool)
    Cte = np.stack([c.mask(te) for c in conds]) if len(te) else np.zeros((len(conds), 0), bool)
    Rva, Rte = va[exit_cols].to_numpy(float), te[exit_cols].to_numpy(float)
    Rtr_nan = tr[exit_cols].to_numpy(float)
    NONE = -1
    tested = 0
    parts = []  # arrays: t, n, mean, a, b, c, e

    def keep(n, m, t, a, b, c):
        nonlocal tested
        tested += n.size
        ok = (n >= min_n) & np.isfinite(t) & (t >= t_keep)
        i, e = np.nonzero(ok)
        if len(i):
            parts.append(np.stack([t[i, e], n[i, e], m[i, e], a(i), b(i), c(i), e.astype(float)], 1))
        return ok

    # --- singles
    n1, m1, t1 = _score(Ctr, Rtr, R2tr, Vtr)
    keep(n1, m1, t1, lambda i: i.astype(float), lambda i: np.full(len(i), NONE, float),
         lambda i: np.full(len(i), NONE, float))
    ok1 = (n1 >= min_n) & np.isfinite(t1)

    # --- all pairs among the most promising conditions
    best_single = np.where(ok1, t1, -np.inf).max(axis=1)
    pool = np.argsort(-best_single)[:max_pairs_conds]
    Cp = Ctr[pool]
    best_pairs = []  # (t, a, b)
    for a_i, a in enumerate(pool):
        Mf = Cp[a_i + 1:] * Ctr[a]
        if not len(Mf):
            continue
        n2, m2, t2 = _score(Mf, Rtr, R2tr, Vtr)
        bj = pool[a_i + 1:]
        keep(n2, m2, t2, lambda i, a=a: np.full(len(i), a, float), lambda i, bj=bj: bj[i].astype(float),
             lambda i: np.full(len(i), NONE, float))
        tb = np.where((n2 >= min_n) & np.isfinite(t2), t2, -np.inf).max(axis=1)
        top = np.argsort(-tb)[:5]
        best_pairs += [(tb[j], a, bj[j]) for j in top if np.isfinite(tb[j])]

    # --- triples: beam-extend the best pairs with every pool condition
    best_pairs.sort(key=lambda x: -x[0])
    for _, a, b in best_pairs[:beam]:
        Mf = Cp * (Ctr[a] * Ctr[b])
        n3, m3, t3 = _score(Mf, Rtr, R2tr, Vtr)
        keep(n3, m3, t3, lambda i, a=a: np.full(len(i), a, float), lambda i, b=b: np.full(len(i), b, float),
             lambda i: pool[i].astype(float))

    C = np.concatenate(parts) if parts else np.zeros((0, 7))
    # --- Benjamini-Hochberg over EVERY test actually run (untracked ones had t<t_keep)
    p = stats.norm.sf(C[:, 0])
    order = np.argsort(p)
    m = max(tested, 1)
    ok = p[order] <= fdr_q * np.arange(1, len(order) + 1) / m
    n_pass = int(np.nonzero(ok)[0].max() + 1) if ok.any() else 0
    passed = order[:n_pass]
    # strongest first, dedup by (condition set, exit)
    passed = passed[np.argsort(-C[passed, 0])][:max_eval]

    Ctr_b = Ctr > 0

    def mask_of(Cx, row):
        a, b, c = (int(row[3]), int(row[4]), int(row[5]))
        mk = Cx[a].copy()
        if b >= 0:
            mk &= Cx[b]
        if c >= 0:
            mk &= Cx[c]
        return mk, tuple(sorted({a, b, c} - {NONE}))

    def st(r):
        r = r[np.isfinite(r)]
        if not len(r):
            return dict(n=0, mean=np.nan, median=np.nan, win=np.nan, trim=np.nan)
        rs = np.sort(r)
        trim = rs[:-max(1, len(r) // 50)].mean() if len(r) > 2 else np.nan  # drop best 2%
        return dict(n=int(len(r)), mean=float(r.mean()), median=float(np.median(r)),
                    win=float((r > 0).mean()), trim=float(trim))

    robust, ranked, dedup = 0, [], set()
    for k in passed:
        row = C[k]
        e = int(row[6])
        mk_tr, ci = mask_of(Ctr_b, row)
        if (ci, e) in dedup:
            continue
        dedup.add((ci, e))
        s_tr = st(Rtr_nan[mk_tr, e])
        if not (s_tr["trim"] > 0):
            continue
        robust += 1
        mk_va, _ = mask_of(Cva, row)
        s_va = st(Rva[mk_va, e])
        base_va = np.nanmean(Rva[:, e]) if len(Rva) else np.nan
        if (s_va["n"] >= max(10, min_n // 3) and s_va["mean"] > 0 and s_va["trim"] > 0
                and s_va["mean"] > base_va):
            ranked.append((s_va["trim"], row, ci, e, s_tr, s_va))
    ranked.sort(key=lambda x: -x[0])

    finals, used = [], set()
    for _, row, ci, e, s_tr, s_va in ranked:
        if ci in used:
            continue  # one exit per condition set (the best on VALID)
        used.add(ci)
        if len(finals) >= top_valid:
            break
        mk_te, _ = mask_of(Cte, row)
        s_te = st(Rte[mk_te, e])
        base = st(Rte[:, e])
        a_in, a_out = Rte[mk_te, e], Rte[~mk_te, e]
        a_in, a_out = a_in[np.isfinite(a_in)], a_out[np.isfinite(a_out)]
        p_lift = (float(stats.ttest_ind(a_in, a_out, equal_var=False, alternative="greater").pvalue)
                  if len(a_in) > 2 and len(a_out) > 2 else 1.0)
        finals.append({
            "rule": " AND ".join(str(conds[c]) for c in ci), "exit": exit_cols[e][2:],
            "train": s_tr, "valid": s_va, "test": s_te, "test_baseline_all_tokens": base,
            "test_lift_vs_baseline": s_te["mean"] - base["mean"] if s_te["n"] else None,
            # evidence = profitable after costs, robust to the best trades, AND better than buying everything
            "test_p_lift": p_lift,
            # evidence = profitable after costs, robust to the best trades, AND significantly better
            # than the tokens it rejects (Bonferroni over the finals tested once on TEST)
            "test_pass": bool(s_te["n"] >= 10 and s_te["mean"] > 0 and s_te["trim"] > 0
                              and p_lift < 0.05 / top_valid),
        })
    base_tr = np.nanmean(Rtr_nan, axis=0)
    out = {
        "T": T, "rows": {"train": len(tr), "valid": len(va), "test": len(te)},
        "n_conditions": len(conds), "hypotheses_tested": int(tested),
        "fdr_survivors": n_pass, "robust_train": robust, "valid_survivors": len(ranked),
        "train_baseline_best_exit_mean": float(np.nanmax(base_tr)),
        "finals": finals,
    }
    if verbose:
        print(f"T={T}s tested={tested:,} fdr={n_pass:,} robust={robust} "
              f"valid={len(ranked)} test_pass={sum(f['test_pass'] for f in finals)}", flush=True)
    return out
