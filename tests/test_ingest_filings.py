"""Each ingested filing gets its own text, not the latest filing's text repeated."""
import importlib.util
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from src.data.models import Filing
from src.data.providers import edgar


def _load_script(monkeypatch, tmp_path):
    monkeypatch.setattr("config.settings.settings.VECTOR_STORE_DIR", str(tmp_path / "vectorstore"))
    path = Path(__file__).resolve().parents[1] / "scripts" / "ingest_filings.py"
    spec = importlib.util.spec_from_file_location("ingest_filings_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ingest_fetches_each_filings_own_text(monkeypatch, tmp_path):
    script = _load_script(monkeypatch, tmp_path)
    filings = [
        Filing(ticker="NVDA", filing_type="10-K", filed_date=date(2026, 2, 1), url="u", accession_number="A-2026"),
        Filing(ticker="NVDA", filing_type="10-K", filed_date=date(2025, 2, 1), url="u", accession_number="A-2025"),
    ]
    fetched, ingested = [], []

    def get_filing_text(ticker, filing_type, accession_number=None):
        fetched.append(accession_number)
        return f"text of {accession_number}"

    monkeypatch.setattr(script, "provider", SimpleNamespace(
        get_filings=lambda ticker, filing_type, limit: filings,
        get_filing_text=get_filing_text,
    ))
    monkeypatch.setattr(script, "pipeline", SimpleNamespace(
        ingest=lambda **kw: ingested.append((kw["filed_date"], kw["text"])) or 1,
        store=SimpleNamespace(count=lambda: len(ingested)),
    ))

    script.ingest("NVDA", "10-K", limit=2)

    assert fetched == ["A-2026", "A-2025"]
    assert ingested == [("2026-02-01", "text of A-2026"), ("2025-02-01", "text of A-2025")]


def test_get_filing_text_looks_up_by_accession_number(monkeypatch):
    looked_up = []

    class FakeFilings:
        def get(self, accession_number):
            looked_up.append(accession_number)
            return SimpleNamespace(document=SimpleNamespace(text=lambda: f"doc {accession_number}"))

        def latest(self, n):
            raise AssertionError("should look up the requested filing, not the latest")

    monkeypatch.setattr(edgar, "Company", lambda ticker: SimpleNamespace(get_filings=lambda form: FakeFilings()))

    assert edgar.EdgarProvider().get_filing_text("NVDA", "10-K", "A-2025") == "doc A-2025"
    assert looked_up == ["A-2025"]
