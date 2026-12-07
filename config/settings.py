import os

from dotenv import load_dotenv

load_dotenv()

# Values shipped in .env.example. A user who copies it to .env without editing it
# ends up with these strings, which are non-empty but not real keys.
_PLACEHOLDER_KEYS = {"your-anthropic-api-key", "your-fred-api-key"}


def is_unset_key(value: str | None) -> bool:
    """True if an API key is missing, blank, or still the .env.example placeholder."""
    stripped = (value or "").strip()
    return not stripped or stripped in _PLACEHOLDER_KEYS


class Settings:
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    FRED_API_KEY: str = os.getenv("FRED_API_KEY", "")
    DEFAULT_MODEL: str = os.getenv("DEFAULT_MODEL", "claude-sonnet-5")
    CACHE_TTL: int = int(os.getenv("CACHE_TTL", "3600"))
    CACHE_DB_PATH: str = os.getenv("CACHE_DB_PATH", "data/cache.db")
    VECTOR_STORE_DIR: str = os.getenv("VECTOR_STORE_DIR", "data/vectorstore")
    # Soft cap on estimated Anthropic spend per committee run, in USD. 0 disables it.
    MAX_RUN_COST_USD: float = float(os.getenv("MAX_RUN_COST_USD", "1.00"))

    def check_keys(self) -> tuple[list[str], list[str]]:
        """Return (errors, warnings) for missing or placeholder API keys.

        Called by the CLI before a run starts, not at import, so tests and CI can
        import settings without any keys set.
        """
        errors, warnings = [], []
        if is_unset_key(self.ANTHROPIC_API_KEY):
            errors.append(
                "ANTHROPIC_API_KEY is not set. Create a key at https://console.anthropic.com/settings/keys "
                "and add it to .env (copy .env.example to get started)."
            )
        if is_unset_key(self.FRED_API_KEY):
            warnings.append(
                "FRED_API_KEY is not set, so economic indicators will be skipped. "
                "Get a free key at https://fred.stlouisfed.org/docs/api/api_key.html"
            )
        return errors, warnings


settings = Settings()
