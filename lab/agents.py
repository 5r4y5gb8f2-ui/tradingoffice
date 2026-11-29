"""Multi-agent filter pipeline: every agent has ONE job, a final DecisionAgent
decides buy / no-buy, and an ExitAgent decides when to sell.

Agents are deterministic and cheap so they can run on every launch. Each returns
a Verdict: score in [0,1], optional hard veto, and human-readable reasons.
Thresholds here are starting defaults; the hypothesis search (lab/search.py)
is what should replace them with out-of-sample-validated rules.

Execution is PAPER ONLY. There is deliberately no live executor in this repo.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Verdict:
    agent: str
    score: float
    veto: bool = False
    reasons: list[str] = field(default_factory=list)


class Agent:
    name = "agent"
    weight = 1.0

    def evaluate(self, f: dict) -> Verdict:  # f = features_at(...) output
        raise NotImplementedError


def _clip(x: float) -> float:
    return max(0.0, min(1.0, x))


class SecurityAgent(Agent):
    """Rug / honeypot filter. For pump.fun tokens mint & freeze authority are
    revoked by the program, so this focuses on dev behaviour and bundling; for
    Raydium/Meteora launches it also checks authorities, LP lock and RugCheck."""
    name, weight = "security", 2.0

    def evaluate(self, f):
        r, veto = [], False
        if f.get("mint_authority") or f.get("freeze_authority"):
            veto = True; r.append("mint/freeze authority aktif")
        if f.get("rugcheck_score", 0) > 5000:
            veto = True; r.append("RugCheck riskli")
        if f["dev_sold_frac"] >= 0.5:
            veto = True; r.append("dev tokenlerinin yarısından fazlasını sattı")
        if f["bundle_share_2s"] >= 0.25:
            veto = True; r.append("ilk 2 saniyede arzın %25+'i bundle ile alındı")
        s = 1 - _clip(f["bundle_share_2s"] / 0.25) * 0.6 - f["dev_sold_frac"] * 0.4
        return Verdict(self.name, _clip(s), veto, r)


class DevWalletAgent(Agent):
    """Creator history: serial deployers are mostly ruggers."""
    name, weight = "dev", 1.0

    def evaluate(self, f):
        r, veto = [], False
        prev, wins = f["creator_prev_launches"], f["creator_prev_winners"]
        if prev >= 5 and wins == 0:
            veto = True; r.append(f"seri deployer: {prev} önceki token, 0 başarılı")
        s = 0.6 + 0.2 * min(wins, 2) - 0.08 * min(prev, 5)
        if f["dev_buy_pct"] > 0.10:
            s -= 0.3; r.append("dev arzın %10+'ını tutuyor")
        return Verdict(self.name, _clip(s), veto, r)


class HolderAgent(Agent):
    """Holder concentration."""
    name, weight = "holders", 1.5

    def evaluate(self, f):
        r, veto = [], False
        if f["top10_share"] >= 0.45:
            veto = True; r.append("top10 cüzdan arzın %45+'ı")
        s = 1 - _clip((f["top10_share"] - 0.10) / 0.35)
        if f["holders"] < 10:
            s *= 0.5; r.append("çok az holder")
        return Verdict(self.name, _clip(s), veto, r)


class FlowAgent(Agent):
    """Order flow: real demand vs. wash / bot churn."""
    name, weight = "flow", 2.0

    def evaluate(self, f):
        r = []
        s = 0.0
        s += 0.35 * _clip(f["uniq_buyers"] / 40)
        bcr = f["buy_count_ratio"]
        if bcr == bcr:  # not NaN
            s += 0.25 * _clip((bcr - 0.4) / 0.4)
        s += 0.2 * _clip(f["net_flow_sol"] / 10)
        s += 0.2 * _clip(f["flow_last30_sol"] / 3)
        if f["trades_per_trader"] == f["trades_per_trader"] and f["trades_per_trader"] > 4:
            s *= 0.6; r.append("aynı cüzdanlar tekrar tekrar işlem yapıyor (wash şüphesi)")
        return Verdict(self.name, _clip(s), False, r)


class MomentumAgent(Agent):
    """Bonding-curve speed and drawdown."""
    name, weight = "momentum", 1.5

    def evaluate(self, f):
        r, veto = [], False
        if f["drawdown_from_peak"] <= -0.5:
            veto = True; r.append("zirveden %50+ düşmüş")
        if f["progress"] >= 0.9:
            r.append("migrasyona çok yakın, risk/ödül zayıf")
        s = 0.5 * _clip(f["prog_speed_per_min"] / 0.3) + 0.3 * _clip(f["prog_accel"] / 0.1 + 0.5) \
            + 0.2 * (1 - _clip(-f["drawdown_from_peak"] / 0.5))
        return Verdict(self.name, _clip(s), veto, r)


class SocialAgent(Agent):
    """Metadata socials. Plug in X/Telegram activity or an LLM narrative score here."""
    name, weight = "social", 0.5

    def evaluate(self, f):
        s = 0.2 + 0.25 * f["n_socials"] + (0.05 if f.get("desc_len", 0) and f["desc_len"] > 30 else 0)
        return Verdict(self.name, _clip(s), False, [])


class SmartMoneyAgent(Agent):
    """Wallets that were early in >=2 past winners (point-in-time) and bot share."""
    name, weight = "smart_money", 1.5

    def evaluate(self, f):
        r = []
        s = 0.3 + 0.25 * min(f["smart_early_buyers"], 3)
        b = f["bot_trader_share"]
        if b == b and b > 0.6:
            s -= 0.3; r.append("işlemcilerin çoğu bot")
        return Verdict(self.name, _clip(s), False, r)


class RegimeAgent(Agent):
    """Market heat: launch rate in the last 10 minutes."""
    name, weight = "regime", 0.5

    def evaluate(self, f):
        return Verdict(self.name, _clip(f["launches_last10m"] / 300), False, [])


class StrategyAgent(Agent):
    """Applies rules that PASSED the out-of-sample test in lab/search.py.
    rules: list of list[(feature, op, threshold)]."""
    name, weight = "strategy", 3.0

    def __init__(self, rules=None):
        self.rules = rules or []

    def evaluate(self, f):
        for rule in self.rules:
            if all(_cmp(f.get(k), op, v) for k, op, v in rule):
                return Verdict(self.name, 1.0, False, ["doğrulanmış kural eşleşti: " +
                                                       " & ".join(f"{k}{op}{v}" for k, op, v in rule)])
        return Verdict(self.name, 0.0, False, [])


def _cmp(x, op, v):
    if x is None or x != x:
        return False
    return x >= v if op == ">=" else x <= v if op == "<=" else x == v


@dataclass
class Decision:
    buy: bool
    score: float
    size_sol: float
    verdicts: list[Verdict]

    def explain(self) -> str:
        lines = [f"{'AL' if self.buy else 'ALMA'}  skor={self.score:.2f}  boyut={self.size_sol} SOL"]
        for v in self.verdicts:
            tag = "VETO" if v.veto else f"{v.score:.2f}"
            lines.append(f"  {v.agent:<12} {tag:<5} {'; '.join(v.reasons)}")
        return "\n".join(lines)


class RiskAgent:
    """Position sizing and portfolio limits (paper)."""

    def __init__(self, bankroll_sol=1.0, per_trade=0.02, max_open=5, daily_loss_limit=0.1):
        self.bankroll = bankroll_sol
        self.per_trade = per_trade
        self.max_open = max_open
        self.daily_loss_limit = daily_loss_limit
        self.open = 0
        self.day_pnl = 0.0

    def size(self, score: float) -> float:
        if self.open >= self.max_open or self.day_pnl <= -self.daily_loss_limit * self.bankroll:
            return 0.0
        return round(self.bankroll * self.per_trade * (0.5 + score / 2), 4)


class DecisionAgent:
    """Final authority: any veto -> no buy. Otherwise weighted score; if a
    validated strategy exists it must match (require_strategy=True)."""

    def __init__(self, agents=None, threshold=0.62, require_strategy=True, risk: RiskAgent | None = None):
        self.agents = agents or default_agents()
        self.threshold = threshold
        self.require_strategy = require_strategy
        self.risk = risk or RiskAgent()

    def decide(self, f: dict) -> Decision:
        vs = [a.evaluate(f) for a in self.agents]
        if any(v.veto for v in vs):
            return Decision(False, 0.0, 0.0, vs)
        core = [(v, a) for v, a in zip(vs, self.agents) if a.name != "strategy"]
        w = sum(a.weight for _, a in core)
        score = sum(v.score * a.weight for v, a in core) / w
        strat = next((v for v in vs if v.agent == "strategy"), None)
        has_rules = any(isinstance(a, StrategyAgent) and a.rules for a in self.agents)
        if self.require_strategy and has_rules and (strat is None or strat.score < 1):
            return Decision(False, score, 0.0, vs)
        size = self.risk.size(score) if score >= self.threshold else 0.0
        return Decision(size > 0, score, size, vs)


def default_agents(strategy_rules=None):
    return [SecurityAgent(), DevWalletAgent(), HolderAgent(), FlowAgent(), MomentumAgent(),
            SocialAgent(), SmartMoneyAgent(), RegimeAgent(), StrategyAgent(strategy_rules)]


class ExitAgent:
    """Sell decision for an open position, evaluated on every trade.
    Exits: take profit (partial), stop loss, trailing stop, time stop,
    dev dump, sell-pressure spike, approaching migration."""

    def __init__(self, tp=2.0, tp_fraction=0.5, sl=0.6, trail=0.3, max_minutes=10):
        self.tp, self.tp_fraction, self.sl, self.trail, self.max_minutes = tp, tp_fraction, sl, trail, max_minutes

    def decide(self, pos: dict, state: dict) -> tuple[float, str]:
        """pos: {entry_price, peak, opened_ms, tp_done}; state: {price, t, dev_sold_frac,
        sells_last30_share, progress}. Returns (fraction_to_sell, reason)."""
        m = state["price"] / pos["entry_price"]
        pk = max(pos["peak"], m)
        pos["peak"] = pk
        if state.get("dev_sold_frac", 0) >= 0.5:
            return 1.0, "dev sattı"
        if m <= self.sl:
            return 1.0, "stop-loss"
        if pk >= 1.5 and m <= pk * (1 - self.trail):
            return 1.0, "takip eden stop"
        if not pos.get("tp_done") and m >= self.tp:
            pos["tp_done"] = True
            return self.tp_fraction, "kâr al (kısmi)"
        if (state["t"] - pos["opened_ms"]) / 60_000 >= self.max_minutes:
            return 1.0, "süre doldu"
        if state.get("sells_last30_share", 0) and state["sells_last30_share"] > 0.8 and m > 1:
            return 1.0, "satış baskısı"
        if state.get("progress", 0) >= 0.97:
            return 1.0, "migrasyon öncesi çıkış"
        return 0.0, ""
