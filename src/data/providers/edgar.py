from datetime import date

import edgar
from edgar import Company

from src.data.cache import cached
from src.data.models import Filing, FinancialStatements
from src.data.providers.base import FilingsProvider

edgar.set_identity("AutonomousInvestmentCommittee research@example.com")

class EdgarProvider(FilingsProvider):
    # v2: entries now include accession_number; the new prefix skips older cached lists without it
    @cached("filings_v2", ttl=86400, model_name=list[Filing])
    def get_filings(self, ticker: str, filing_type: str, limit: int = 5) -> list[Filing]:
        company = Company(ticker)
        filings = company.get_filings(form=filing_type)

        # latest(1) returns a single object, latest(n>1) returns a collection
        if limit == 1:
            latest = [filings.latest(1)]
        else:
            latest = list(filings.latest(limit))

        results = []
        for filing in latest:
            results.append(Filing(
                ticker=ticker,
                filing_type=filing_type,
                filed_date=date.fromisoformat(str(filing.filing_date)),
                url=filing.homepage_url,
                description=f"{filing.company} {filing.form}",
                accession_number=filing.accession_no,
            ))
        return results

    @cached("financials", ttl=86400, model_name=FinancialStatements)
    def get_financial_statements(self, ticker: str, period: str = "annual") -> FinancialStatements:
        company = Company(ticker)
        form = "10-K" if period == "annual" else "10-Q"
        filing = company.get_filings(form=form).latest(1)
        obj = filing.data_object()

        return FinancialStatements(
            ticker=ticker,
            income_statement=self._extract_statement(obj, "income"),
            balance_sheet=self._extract_statement(obj, "balance"),
            cash_flow=self._extract_statement(obj, "cash"),
            period=period,
        )

    @cached("filing_text", ttl=604800, model_name=str)
    def get_filing_text(self, ticker: str, filing_type: str, accession_number: str | None = None) -> str:
        """Text of one filing: the one with this accession number, or the latest if none is given."""
        company = Company(ticker)
        filings = company.get_filings(form=filing_type)
        filing = filings.get(accession_number) if accession_number else filings.latest(1)
        if filing is None:
            raise ValueError(f"No {filing_type} filing {accession_number} found for {ticker}")
        doc = filing.document
        return doc.text() if doc else ""

    def _extract_statement(self, obj, statement_type: str) -> dict:
        try:
            if statement_type == "income":
                return obj.income_statement.to_dict()
            elif statement_type == "balance":
                return obj.balance_sheet.to_dict()
            elif statement_type == "cash":
                return obj.cash_flow_statement.to_dict()
        except (AttributeError, Exception):
            return {}
        return {}
