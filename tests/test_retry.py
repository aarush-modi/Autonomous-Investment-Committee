"""Data providers retry transient failures (rate limits, dropped connections) with backoff."""
import xml.etree.ElementTree as ET
from urllib.error import URLError

import pytest
from yfinance.exceptions import YFRateLimitError

from src.data import retry
from src.data.providers import fred, yahoo
from src.data.retry import retry_transient


@pytest.fixture
def sleeps(monkeypatch):
    """Record backoff delays instead of actually sleeping."""
    delays = []
    monkeypatch.setattr(retry.time, "sleep", delays.append)
    return delays


def _flaky(failures):
    """A function that raises each exception in `failures` in turn, then returns 'ok'."""
    calls = []

    def func():
        calls.append(1)
        if len(calls) <= len(failures):
            raise failures[len(calls) - 1]
        return "ok"

    return func, calls


def test_retries_transient_errors_then_succeeds(sleeps):
    func, calls = _flaky([ConnectionError(), ConnectionError()])
    wrapped = retry_transient(lambda e: isinstance(e, ConnectionError), attempts=3, base_delay=2.0)(func)

    assert wrapped() == "ok"
    assert len(calls) == 3
    # Exponential backoff with 50-100% jitter: ~2s then ~4s
    assert 1.0 <= sleeps[0] <= 2.0
    assert 2.0 <= sleeps[1] <= 4.0


def test_non_transient_error_is_raised_immediately(sleeps):
    func, calls = _flaky([KeyError("bug")])
    wrapped = retry_transient(lambda e: isinstance(e, ConnectionError))(func)

    with pytest.raises(KeyError):
        wrapped()
    assert len(calls) == 1
    assert sleeps == []


def test_gives_up_after_max_attempts(sleeps):
    func, calls = _flaky([ConnectionError()] * 5)
    wrapped = retry_transient(lambda e: True, attempts=3)(func)

    with pytest.raises(ConnectionError):
        wrapped()
    assert len(calls) == 3
    assert len(sleeps) == 2


def test_backoff_is_capped(sleeps):
    func, _ = _flaky([ConnectionError()] * 4)
    wrapped = retry_transient(lambda e: True, attempts=5, base_delay=10.0, max_delay=15.0)(func)

    wrapped()
    assert max(sleeps) <= 15.0


def test_yahoo_quote_survives_rate_limit(monkeypatch, sleeps):
    class FakeTicker:
        info = {"currentPrice": 100.0, "previousClose": 100.0, "volume": 1, "marketCap": 1.0}

    attempts = []

    def ticker_factory(symbol):
        attempts.append(symbol)
        if len(attempts) == 1:
            raise YFRateLimitError()
        return FakeTicker()

    monkeypatch.setattr("src.data.providers.yahoo.yf.Ticker", ticker_factory)
    provider = yahoo.YahooFinanceProvider()

    assert provider.get_quote("AAPL").price == 100.0
    assert len(attempts) == 2
    # Retry sits below @cached, so a second call is a cache hit with no new request
    assert provider.get_quote("AAPL").price == 100.0
    assert len(attempts) == 2


@pytest.mark.parametrize("error, transient", [
    (ValueError("Too Many Requests.  Exceeded Rate Limit"), True),
    (ValueError("No data exists for series id: NOTASERIES"), False),
    (ValueError("Bad Request.  The value for variable api_key is not registered."), False),
    (URLError("connection reset"), True),
    (TimeoutError(), True),
    (ET.ParseError("not xml"), True),
])
def test_fred_transient_classification(error, transient):
    assert fred._is_transient(error) is transient
