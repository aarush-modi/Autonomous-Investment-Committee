import os
import xml.etree.ElementTree as ET
from datetime import date
from urllib.error import URLError

from fredapi import Fred

from config.settings import is_unset_key
from src.data.cache import cached
from src.data.providers.base import EconomicDataProvider
from src.data.retry import retry_transient


class FredKeyMissingError(RuntimeError):
    pass


def _is_transient(e: Exception) -> bool:
    # fredapi turns every HTTP error into ValueError(<message from FRED's XML body>),
    # so a 429 can only be recognised by its message.
    if isinstance(e, ValueError):
        msg = str(e).lower()
        return "too many requests" in msg or "rate limit" in msg
    # Network failures pass through as URLError/socket errors. A 5xx with an HTML
    # body makes fredapi's XML parse fail, which surfaces as ParseError.
    return isinstance(e, (URLError, TimeoutError, ConnectionError, ET.ParseError))


class FredProvider(EconomicDataProvider):
    def __init__(self):
        # The client is built on first use, not here, so importing the FRED tools
        # (and every agent that uses them) works without a key.
        self._client = None

    @property
    def client(self) -> Fred:
        if self._client is None:
            api_key = os.getenv("FRED_API_KEY")
            if is_unset_key(api_key):
                raise FredKeyMissingError("FRED_API_KEY is not set")
            self._client = Fred(api_key=api_key)
        return self._client

    @cached("fred_series", ttl=86400, model_name=dict)
    @retry_transient(_is_transient)
    def get_series(self, series_id: str, start: date, end: date) -> dict:
        data = self.client.get_series(series_id, observation_start=start, observation_end=end)
        return {
            "series_id": series_id,
            "title": self._get_series_name(series_id),
            "data": {str(d): float(v) for d, v in data.dropna().items()},
        }

    def _get_series_name(self, series_id: str) -> str:
        try:
            info = self.client.get_series_info(series_id)
            return info["title"]
        except Exception:
            return series_id
