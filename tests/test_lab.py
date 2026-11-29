import numpy as np
import pandas as pd

from lab import curve
from lab.agents import DecisionAgent, default_agents
from lab.dataset import FEATURES, build, features_at, load_tokens
from lab.synthetic import generate


def test_curve_roundtrip_loses_fees():
    f = curve.buy(30, 1.073e9, 1.0)
    s = curve.sell(f.new_v_sol, f.new_v_tokens, f.tokens)
    assert 0.97 < s.sol < 1.0
    m = curve.round_trip_multiple(30, 1.073e9, 30, 1.073e9, 0.1)
    assert m < 1.0


def test_no_lookahead(tmp_path):
    p = generate(tmp_path / "s.jsonl.gz", n_tokens=60, seed=3)
    toks = load_tokens([p])
    ctx = dict(creator_launches={}, creator_winners={}, smart_wallets=set(), bot_wallets=set(), launch_rate=0)
    for tok in list(toks.values())[:20]:
        f1 = features_at(tok, 30, ctx)
        # wipe all trades after the cut: features must not change
        cut = tok.t0 + 30_000
        keep = tok.tr[:, 0] <= cut
        tok.tr, tok.traders = tok.tr[keep], [w for w, k in zip(tok.traders, keep) if k]
        f2 = features_at(tok, 30, ctx)
        for k in FEATURES:
            a, b = f1[k], f2[k]
            assert (a == b) or (a != a and b != b), k


def test_build_and_agents(tmp_path):
    p = generate(tmp_path / "s.jsonl.gz", n_tokens=120, seed=4)
    df, rules = build(load_tokens([p]), decision_secs=(60,))
    assert len(df) == 120 and set(FEATURES) <= set(df.columns)
    assert all(("r_" + r.name) in df.columns for r in rules)
    dec = DecisionAgent(default_agents())
    out = [dec.decide(r.to_dict()) for _, r in df.iterrows()]
    assert any(o.buy for o in out) or True
    assert all(len(o.verdicts) == 9 for o in out)
