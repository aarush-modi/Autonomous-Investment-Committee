import argparse
import asyncio
import sys

from anthropic import AuthenticationError

from config.settings import settings
from src.core.cost import start_run
from src.data.cache import get_cache
from src.pipeline.runner import run_committee


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Autonomous Investment Committee")
    parser.add_argument("--ticker", required=True, help="Stock ticker (e.g. AAPL, NVDA)")
    parser.add_argument("--hypothesis", required=True, help="Investment hypothesis to evaluate")
    parser.add_argument("--output", default=None, help="Output path for the report (default: data/reports/<ticker>_analysis.md)")
    parser.add_argument(
        "--max-cost", type=float, default=settings.MAX_RUN_COST_USD,
        help="Soft cap on estimated Anthropic API spend for this run, in USD (default: %(default).2f; 0 = no cap). "
             "In-flight calls finish and the Chair writes a final answer, so a run can go slightly over.",
    )
    parser.add_argument(
        "--no-cache", action="store_true",
        help="Fetch fresh market, economic and filing data instead of reading cached responses "
             "(fresh results are still cached for later runs)",
    )
    args = parser.parse_args(argv)

    # Check keys before any API call, so a missing key costs nothing and gives a clear message.
    errors, warnings = settings.check_keys()
    for warning in warnings:
        print(f"Warning: {warning}", file=sys.stderr)
    if errors:
        for error in errors:
            print(f"Error: {error}", file=sys.stderr)
        return 1

    output = args.output or f"data/reports/{args.ticker.lower()}_analysis.md"
    if args.no_cache:
        get_cache().skip_reads = True
    tracker = start_run(args.max_cost)
    try:
        completed = asyncio.run(run_committee(args.ticker, args.hypothesis, output))
    except AuthenticationError:
        # The key is set but Anthropic rejected it (typo, revoked, or wrong account).
        print(
            "Error: Anthropic rejected ANTHROPIC_API_KEY. Check that the key in .env is correct "
            "and still active at https://console.anthropic.com/settings/keys",
            file=sys.stderr,
        )
        return 1
    finally:
        # Printed even when the run fails partway, since those calls were still billed
        if tracker.by_agent:
            print("\n" + tracker.summary())
    return 0 if completed else 1


if __name__ == "__main__":
    sys.exit(main())
