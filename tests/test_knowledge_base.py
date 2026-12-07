"""search_knowledge_base degrades gracefully when the vector store has nothing to search.

Runs offline: the store is a temp ChromaDB with a fake embedder, so no model download.
"""
import pytest

from src.rag.store import VectorStore
from src.tools.research import vector_search


class FakeEmbedder:
    def embed(self, text):
        return [1.0, 0.0, 0.0]

    def embed_batch(self, texts):
        return [self.embed(t) for t in texts]


class ExplodingEmbedder:
    def embed(self, text):
        raise AssertionError("embedding model should not load for an empty store")


@pytest.fixture
def kb(tmp_path, monkeypatch):
    store = VectorStore(persist_dir=str(tmp_path / "vectorstore"), collection_name="test")
    monkeypatch.setattr(vector_search, "store", store)
    return store


def test_empty_store_returns_guidance_without_loading_model(kb, capsys):
    kb._embedder = ExplodingEmbedder()

    result = vector_search.search_knowledge_base("revenue growth", "nvda")

    assert "no SEC filings have been ingested yet" in result
    assert "search_sec_filings" in result
    # The console hint tells the user how to fill the store
    assert "ingest_filings.py --ticker NVDA" in capsys.readouterr().out


def test_ticker_not_ingested_returns_guidance(kb):
    kb._embedder = FakeEmbedder()
    kb.add("doc1", "Apple revenue grew", {"ticker": "AAPL"})

    result = vector_search.search_knowledge_base("revenue growth", "NVDA")

    assert "no filings for NVDA have been ingested" in result


def test_ingested_ticker_is_searched_case_insensitively(kb):
    kb._embedder = FakeEmbedder()
    kb.add("doc1", "Nvidia data center revenue grew", {"ticker": "NVDA", "filing_type": "10-K", "filed_date": "2026-02-01"})

    result = vector_search.search_knowledge_base("data center", "nvda")

    assert "Knowledge base results" in result
    assert "Nvidia data center revenue grew" in result


def test_ingestion_uppercases_ticker(tmp_path):
    from src.rag.ingest import IngestionPipeline

    store = VectorStore(persist_dir=str(tmp_path / "vectorstore"), collection_name="test")
    store._embedder = FakeEmbedder()
    IngestionPipeline(store=store).ingest("Item 1. Business\nWe make chips.", "nvda", "10-K", "2026-02-01")

    assert store.has_ticker("NVDA")
