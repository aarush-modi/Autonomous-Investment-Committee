"""Per-run Anthropic API cost tracking and a soft spending cap.

Costs are estimated from each response's `usage` and published per-token prices, so they
can drift from your actual bill (the Anthropic Console is authoritative). Update PRICES
when an agent switches models.
"""
import re
from dataclasses import dataclass

# USD per million tokens: (input, output). Anthropic first-party API prices, 2026-11.
PRICES = {
    "claude-sonnet-5": (2.00, 10.00),
    "claude-haiku-4-5": (1.00, 5.00),
}
CACHE_WRITE_MULTIPLIER = 1.25  # 5-minute cache writes (agent.py uses the default ephemeral TTL)
CACHE_READ_MULTIPLIER = 0.10
# Unknown models are billed at the priciest known rate, so the cap errs toward stopping early
_FALLBACK_PRICE = max(PRICES.values())


def _price_for(model: str) -> tuple[float, float]:
    # "claude-haiku-4-5-20251001" -> "claude-haiku-4-5". Exact match after that, because
    # prefix matching would price claude-sonnet-5-5 as claude-sonnet-5.
    base = re.sub(r"-\d{8}$", "", model)
    return PRICES.get(base, _FALLBACK_PRICE)


@dataclass
class AgentUsage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0


class CostTracker:
    def __init__(self, limit_usd: float | None = None):
        # None or <= 0 means no cap
        self.limit_usd = limit_usd if limit_usd and limit_usd > 0 else None
        self.by_agent: dict[str, AgentUsage] = {}

    @property
    def total_usd(self) -> float:
        return sum(u.cost_usd for u in self.by_agent.values())

    def over_budget(self) -> bool:
        return self.limit_usd is not None and self.total_usd >= self.limit_usd

    def record(self, agent_name: str, model: str, usage) -> float:
        """Add one response's usage. Returns that response's estimated cost."""
        if usage is None:
            return 0.0
        input_tokens = getattr(usage, "input_tokens", 0) or 0
        output_tokens = getattr(usage, "output_tokens", 0) or 0
        cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
        cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0

        input_price, output_price = _price_for(model)
        cost = (
            input_tokens * input_price
            + cache_write * input_price * CACHE_WRITE_MULTIPLIER
            + cache_read * input_price * CACHE_READ_MULTIPLIER
            + output_tokens * output_price
        ) / 1_000_000

        entry = self.by_agent.setdefault(agent_name, AgentUsage(model=model))
        entry.input_tokens += input_tokens
        entry.output_tokens += output_tokens
        entry.cache_write_tokens += cache_write
        entry.cache_read_tokens += cache_read
        entry.cost_usd += cost
        return cost

    def summary(self) -> str:
        cap = f" (cap ${self.limit_usd:.2f})" if self.limit_usd else " (no cap)"
        lines = [f"Estimated API cost: ${self.total_usd:.4f}{cap}"]
        for name, u in sorted(self.by_agent.items(), key=lambda kv: -kv[1].cost_usd):
            total_in = u.input_tokens + u.cache_write_tokens + u.cache_read_tokens
            lines.append(
                f"  {name:<18} {u.model:<26} {total_in:>9,} in ({u.cache_read_tokens:,} cached)"
                f" / {u.output_tokens:>7,} out  ${u.cost_usd:.4f}"
            )
        if self.over_budget():
            lines.append("  Cap reached: remaining analysis was cut short. Raise it with --max-cost.")
        return "\n".join(lines)


# One tracker per committee run, shared by the Chair and every sub-agent it delegates to
_tracker = CostTracker()


def get_tracker() -> CostTracker:
    return _tracker


def start_run(limit_usd: float | None) -> CostTracker:
    global _tracker
    _tracker = CostTracker(limit_usd)
    return _tracker
