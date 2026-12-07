import argparse
import asyncio
import sys

from anthropic import AuthenticationError

from config.settings import settings
from src.pipeline.runner import run_committee


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Autonomous Investment Committee")
    parser.add_argument("--ticker", required=True, help="Stock ticker (e.g. AAPL, NVDA)")
    parser.add_argument("--hypothesis", required=True, help="Investment hypothesis to evaluate")
    parser.add_argument("--output", default=None, help="Output path for the report (default: data/reports/<ticker>_analysis.md)")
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
    try:
        asyncio.run(run_committee(args.ticker, args.hypothesis, output))
    except AuthenticationError:
        # The key is set but Anthropic rejected it (typo, revoked, or wrong account).
        print(
            "Error: Anthropic rejected ANTHROPIC_API_KEY. Check that the key in .env is correct "
            "and still active at https://console.anthropic.com/settings/keys",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
