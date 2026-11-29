"""pump.fun bonding-curve math (constant product on virtual reserves).

Values follow PumpPortal's message fields: SOL in whole SOL, tokens in UI units
(total supply 1e9). Fee is charged on the SOL side, both on buys and sells.
"""
from __future__ import annotations

from dataclasses import dataclass

TOTAL_SUPPLY = 1_000_000_000.0
INITIAL_VIRTUAL_TOKENS = 1_073_000_000.0
INITIAL_VIRTUAL_SOL = 30.0
REAL_TOKENS_FOR_SALE = 793_100_000.0  # sold on the curve before migration


def progress(v_tokens: float) -> float:
    """Bonding-curve completion in [0, 1]."""
    p = (INITIAL_VIRTUAL_TOKENS - v_tokens) / REAL_TOKENS_FOR_SALE
    return max(0.0, min(1.0, p))


def price(v_sol: float, v_tokens: float) -> float:
    """Spot price in SOL per token."""
    return v_sol / v_tokens if v_tokens > 0 else float("nan")


def mcap_sol(v_sol: float, v_tokens: float) -> float:
    return price(v_sol, v_tokens) * TOTAL_SUPPLY


@dataclass
class Fill:
    sol: float        # SOL paid (buy) or received (sell), fees included
    tokens: float     # tokens received (buy) or sold (sell)
    avg_price: float
    new_v_sol: float
    new_v_tokens: float


def buy(v_sol: float, v_tokens: float, sol_in: float, fee: float = 0.0125) -> Fill:
    """Buy with sol_in SOL (fee taken first). Returns tokens received."""
    k = v_sol * v_tokens
    net = sol_in * (1 - fee)
    nv_sol = v_sol + net
    nv_tok = k / nv_sol
    out = v_tokens - nv_tok
    return Fill(sol_in, out, sol_in / out if out > 0 else float("inf"), nv_sol, nv_tok)


def sell(v_sol: float, v_tokens: float, tokens_in: float, fee: float = 0.0125) -> Fill:
    """Sell tokens_in tokens. Returns SOL received after fee."""
    k = v_sol * v_tokens
    nv_tok = v_tokens + tokens_in
    nv_sol = k / nv_tok
    gross = v_sol - nv_sol
    net = gross * (1 - fee)
    return Fill(net, tokens_in, net / tokens_in if tokens_in > 0 else 0.0, nv_sol, nv_tok)


def round_trip_multiple(entry_v_sol: float, entry_v_tok: float, exit_v_sol: float, exit_v_tok: float,
                        size_sol: float, fee: float = 0.0125, fixed_cost_sol: float = 0.002) -> float:
    """Net multiple (SOL out / SOL in) for buying size_sol at entry state and selling all at exit state.

    Exit state is the curve state observed at exit time *without* our buy; we
    approximate our own price impact on exit by re-applying our buy to that state.
    fixed_cost_sol covers priority / Jito tips for both legs.
    """
    f = buy(entry_v_sol, entry_v_tok, size_sol, fee)
    # our tokens are still in the market at exit: shift exit state as if our buy were there
    k = exit_v_sol * exit_v_tok
    ex_v_sol = exit_v_sol + size_sol * (1 - fee)
    ex_v_tok = k / ex_v_sol
    s = sell(ex_v_sol, ex_v_tok, f.tokens, fee)
    return (s.sol - fixed_cost_sol) / size_sol
