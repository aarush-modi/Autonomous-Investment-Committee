"""Per-run cost tracking and the soft spending cap."""
from types import SimpleNamespace

import pytest
from conftest import end_turn_response, text_block, tool_use_block

from src.core import cost
from src.core.agent import WRAP_UP_NOTE, BaseAgent
from src.core.message import AgentMessage
from src.core.tool import tool


def usage(input_tokens=0, output_tokens=0, cache_write=0, cache_read=0):
    return SimpleNamespace(
        input_tokens=input_tokens, output_tokens=output_tokens,
        cache_creation_input_tokens=cache_write, cache_read_input_tokens=cache_read,
    )


def with_usage(response, **tokens):
    response.usage = usage(**tokens)
    return response


def tool_call(**tokens):
    return with_usage(SimpleNamespace(stop_reason="tool_use", content=[tool_use_block("lookup", {"q": "x"})]), **tokens)


@tool("Looks something up")
def lookup(q: str) -> str:
    return "data"


class Agent(BaseAgent):
    def __init__(self, wrap_up=False):
        super().__init__(name="Agent", system_prompt="s", model="claude-haiku-4-5-20251001",
                         tools=[lookup], max_tokens=256, temperature=0)
        self.wrap_up_on_budget = wrap_up


class TestPricing:
    def test_dated_model_id_uses_base_price(self):
        assert cost._price_for("claude-haiku-4-5-20251001") == (1.00, 5.00)

    def test_newer_model_is_not_priced_as_its_prefix(self):
        # claude-sonnet-5-5 must not silently match claude-sonnet-5
        assert "claude-sonnet-5-5" not in cost.PRICES
        assert cost._price_for("claude-sonnet-5-5") == cost._FALLBACK_PRICE

    def test_record_prices_cache_reads_and_writes(self):
        tracker = cost.CostTracker()
        # Sonnet 5: $2 in, $10 out per MTok; writes 1.25x, reads 0.1x input
        spent = tracker.record("Chair", "claude-sonnet-5", usage(
            input_tokens=1_000_000, output_tokens=100_000, cache_write=1_000_000, cache_read=1_000_000))
        assert spent == pytest.approx(2.00 + 1.00 + 2.50 + 0.20)
        assert tracker.total_usd == pytest.approx(5.70)

    def test_zero_limit_means_no_cap(self):
        tracker = cost.CostTracker(0)
        tracker.record("A", "claude-haiku-4-5", usage(output_tokens=10_000_000))
        assert not tracker.over_budget()


class TestCap:
    async def test_sub_agent_stops_once_cap_is_reached(self, install_fake_anthropic):
        cost.start_run(0.01)
        # 10k Haiku output tokens = $0.05, over the $0.01 cap
        client = install_fake_anthropic([tool_call(output_tokens=10_000), end_turn_response("never sent")])

        result = await Agent().run(AgentMessage(content="hi", sender="user"))

        assert "stopped early" in result.content
        assert len(client.calls) == 1

    async def test_chair_writes_final_answer_without_tools(self, install_fake_anthropic):
        cost.start_run(0.01)
        client = install_fake_anthropic([
            tool_call(output_tokens=10_000),
            with_usage(SimpleNamespace(stop_reason="end_turn", content=[text_block("Hold, low conviction")]), output_tokens=100),
        ])

        result = await Agent(wrap_up=True).run(AgentMessage(content="hi", sender="user"))

        assert result.content == "Hold, low conviction"
        final_call = client.calls[1]
        assert final_call["tool_choice"] == {"type": "none"}
        assert final_call["messages"][-1]["content"][-1] == {"type": "text", "text": WRAP_UP_NOTE}
        # The wrap-up call is still counted
        assert cost.get_tracker().by_agent["Agent"].output_tokens == 10_100

    async def test_under_cap_runs_normally(self, install_fake_anthropic):
        cost.start_run(1.00)
        client = install_fake_anthropic([tool_call(output_tokens=100), with_usage(end_turn_response("done"), output_tokens=50)])

        result = await Agent().run(AgentMessage(content="hi", sender="user"))

        assert result.content == "done"
        assert "tool_choice" not in client.calls[1]

    def test_summary_flags_cap(self):
        tracker = cost.start_run(0.01)
        tracker.record("Market Data", "claude-haiku-4-5-20251001", usage(input_tokens=5_000, output_tokens=10_000))
        text = tracker.summary()
        assert "Estimated API cost: $0.0550 (cap $0.01)" in text
        assert "Market Data" in text
        assert "Cap reached" in text
