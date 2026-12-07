"""Cache work deferred from step 10: thread safety, prefix delete, purge on open, --no-cache."""
import importlib.util
import threading
from pathlib import Path

from src.data import cache as cache_module
from src.data.cache import Cache, cached


def test_delete_prefix_treats_underscore_literally(tmp_path):
    c = Cache(str(tmp_path / "c.db"))
    c.set("quote_NVDA", 1)
    c.set("quote_AAPL", 2)
    c.set("quoteXNVDA", 3)  # would match LIKE 'quote_%', since _ is a LIKE wildcard
    c.set("historical_NVDA", 4)

    assert c.delete("quote_") == 2
    assert c.get("quote_NVDA") is None and c.get("quote_AAPL") is None
    assert c.get("quoteXNVDA") == 3
    assert c.get("historical_NVDA") == 4


def test_delete_prefix_ignores_percent_sign(tmp_path):
    c = Cache(str(tmp_path / "c.db"))
    c.set("fred_series_GDP", 1)
    assert c.delete("%") == 0
    assert c.get("fred_series_GDP") == 1


def test_expired_rows_are_purged_when_cache_opens(tmp_path):
    path = str(tmp_path / "c.db")
    c = Cache(path)
    c.set("stale", 1, ttl=-1)
    c.set("fresh", 2, ttl=3600)
    c.conn.close()

    reopened = Cache(path)
    keys = [row[0] for row in reopened.conn.execute("SELECT key FROM cache")]
    assert keys == ["fresh"]


def test_shared_cache_is_safe_across_threads(tmp_path):
    c = Cache(str(tmp_path / "c.db"))
    errors = []

    def worker(n):
        try:
            for i in range(50):
                c.set(f"k_{n}_{i}", i)
                assert c.get(f"k_{n}_{i}") == i
        except Exception as e:  # sqlite3.ProgrammingError without check_same_thread=False
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert c.conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0] == 400


def test_skip_reads_fetches_fresh_but_still_writes():
    calls = []

    @cached("price", ttl=3600, model_name=float)
    def fetch(ticker: str) -> float:
        calls.append(ticker)
        return 100.0 + len(calls)

    assert fetch("NVDA") == 101.0
    assert fetch("NVDA") == 101.0  # served from cache
    assert len(calls) == 1

    cache_module.get_cache().skip_reads = True
    assert fetch("NVDA") == 102.0  # fetched fresh
    assert len(calls) == 2

    cache_module.get_cache().skip_reads = False
    assert fetch("NVDA") == 102.0  # the fresh value was written back
    assert len(calls) == 2


def test_cli_no_cache_flag_turns_off_cache_reads(monkeypatch):
    path = Path(__file__).resolve().parents[1] / "scripts" / "run_committee.py"
    spec = importlib.util.spec_from_file_location("run_committee_cli", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setattr(cli.settings, "check_keys", lambda: ([], []))

    async def fake_run(*args):
        return None

    monkeypatch.setattr(cli, "run_committee", fake_run)

    assert cli.main(["--ticker", "NVDA", "--hypothesis", "x", "--no-cache"]) == 0
    assert cache_module.get_cache().skip_reads is True
