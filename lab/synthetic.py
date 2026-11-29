"""Synthetic raw data in recorder format. ONLY for testing the pipeline:
  * signal=True  plants a real pattern -> search must find it out-of-sample
  * signal=False pure noise           -> search must find (almost) nothing
Never report numbers from this as market evidence.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np

from . import curve


def generate(path: Path, n_tokens: int = 3000, signal: bool = True, seed: int = 0,
             minutes_apart: float = 0.15) -> Path:
    rng = np.random.default_rng(seed)
    wallets = [f"W{i:05d}" for i in range(4000)]
    path.parent.mkdir(parents=True, exist_ok=True)
    t = 1_760_000_000_000
    with gzip.open(path, "wt") as f:
        def w(rec):
            f.write(json.dumps(rec) + "\n")
        for k in range(n_tokens):
            t += int(rng.exponential(minutes_apart * 60_000))
            mint = f"M{k:06d}"
            creator = wallets[rng.integers(0, 300)]
            vs, vt = curve.INITIAL_VIRTUAL_SOL, curve.INITIAL_VIRTUAL_TOKENS
            dev_sol = float(rng.choice([0.0, 0.5, 1.0, 2.0]))
            if dev_sol:
                fl = curve.buy(vs, vt, dev_sol, 0.0)
                vs, vt, dev_tok = fl.new_v_sol, fl.new_v_tokens, fl.tokens
            else:
                dev_tok = 0.0
            w({"_t": t, "_k": "create", "txType": "create", "mint": mint, "traderPublicKey": creator,
               "name": f"Tok{k}", "symbol": f"T{k}", "solAmount": dev_sol, "initialBuy": dev_tok,
               "vSolInBondingCurve": vs, "vTokensInBondingCurve": vt, "uri": ""})
            hype = rng.random()                       # hidden quality
            n_early = int(rng.poisson(5 + 40 * hype)) if signal else int(rng.poisson(25))
            # early phase (first 60s): many distinct buyers when hype is high
            bal: dict[str, float] = {creator: dev_tok}
            tt = t
            for _ in range(n_early):
                tt += int(rng.exponential(60_000 / max(n_early, 1)))
                wal = wallets[rng.integers(300, 4000)]
                sol = float(rng.lognormal(-2.0, 1.0))
                fl = curve.buy(vs, vt, sol, 0.0)
                vs, vt = fl.new_v_sol, fl.new_v_tokens
                bal[wal] = bal.get(wal, 0) + fl.tokens
                w({"_t": tt, "_k": "trade", "txType": "buy", "mint": mint, "traderPublicKey": wal,
                   "solAmount": sol, "tokenAmount": fl.tokens, "vSolInBondingCurve": vs,
                   "vTokensInBondingCurve": vt, "newTokenBalance": bal[wal]})
            # later phase: drift depends on hype only if signal, plus fat-tailed noise
            drift = (hype - 0.55) * 0.6 if signal else -0.05
            for _ in range(int(rng.poisson(40))):
                tt += int(rng.exponential(20_000))
                if tt > t + 29 * 60_000:
                    break
                is_buy = rng.random() < 0.5 + drift
                wal = wallets[rng.integers(300, 4000)]
                if is_buy:
                    sol = float(rng.lognormal(-1.5, 1.2))
                    fl = curve.buy(vs, vt, sol, 0.0)
                    vs, vt = fl.new_v_sol, fl.new_v_tokens
                    bal[wal] = bal.get(wal, 0) + fl.tokens
                    tok = fl.tokens
                else:
                    holders = [h for h, b in bal.items() if b > 0]
                    if not holders:
                        continue
                    wal = holders[rng.integers(0, len(holders))]
                    tok = bal[wal] * float(rng.uniform(0.3, 1.0))
                    fl = curve.sell(vs, vt, tok, 0.0)
                    vs, vt = fl.new_v_sol, fl.new_v_tokens
                    bal[wal] -= tok
                    sol = fl.sol
                w({"_t": tt, "_k": "trade", "txType": "buy" if is_buy else "sell", "mint": mint,
                   "traderPublicKey": wal, "solAmount": sol, "tokenAmount": tok,
                   "vSolInBondingCurve": vs, "vTokensInBondingCurve": vt, "newTokenBalance": bal[wal]})
                if curve.progress(vt) >= 1.0:
                    w({"_t": tt + 1, "_k": "migrate", "txType": "migrate", "mint": mint})
                    break
    return path
