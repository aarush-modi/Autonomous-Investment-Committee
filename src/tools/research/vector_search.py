from config.settings import settings
from src.core.tool import tool
from src.rag.store import VectorStore

store = None

def get_store() -> VectorStore:
    global store
    if store is None:
        store = VectorStore(persist_dir=settings.VECTOR_STORE_DIR)
    return store


def _not_ingested(reason: str, ticker: str) -> str:
    print(f"  Knowledge base: {reason}. To add filings, run: python scripts/ingest_filings.py --ticker {ticker}")
    return (
        f"Knowledge base search unavailable: {reason}. "
        "Use search_sec_filings and get_financial_statements for filing data instead, "
        "and note in your answer that the knowledge base had no ingested filings for this ticker."
    )


@tool("Searches the knowledge base of ingested SEC filings for relevant information")
def search_knowledge_base(query: str, ticker: str) -> str:
    ticker = ticker.upper()
    kb = get_store()

    # Check before searching: these are cheap, while search() has to load the embedding model
    if kb.count() == 0:
        return _not_ingested("no SEC filings have been ingested yet", ticker)
    if not kb.has_ticker(ticker):
        return _not_ingested(f"no filings for {ticker} have been ingested", ticker)

    results = kb.search(query, n_results=5, where={"ticker": ticker})

    if not results:
        return f"No results found for '{query}' related to {ticker}"

    lines = [f"Knowledge base results for '{query}' ({ticker}):"]
    for r in results:
        meta = r["metadata"]
        lines.append(
            f"\n[{meta.get('filing_type', '?')} — {meta.get('filed_date', '?')}]\n"
            f"{r['text'][:500]}"
        )
    return "\n".join(lines)
