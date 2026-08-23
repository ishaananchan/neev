"""
credit_exporter.py — OWNER: Rajnandni
Mudra / SHG credit-readiness exporter.

CONTRACT — the only functions app.py should call:
    calculate_financial_metrics(transactions: list[dict]) -> dict
        (matches schemas.CREDIT_METRICS_SCHEMA_EXAMPLE — already implemented
        below, feel free to add more metrics)
    generate_summary_report(metrics: dict, business_name: str) -> str
        (plain-text/markdown, 1-page — TODO: reshape this to match an actual
        Mudra/SHG loan application format once you've looked at a sample form)

database.get_transactions() gives you the raw list calculate_financial_metrics
expects. Test standalone with:
    python credit_exporter.py
"""

from datetime import date


def _display_date(iso_date_str: str) -> str:
    """Formats a stored ISO 'YYYY-MM-DD' date string as DD/MM/YYYY for the
    printed report only — calculate_financial_metrics' own period_start/
    period_end stay ISO, since other code may still rely on that format.
    Falls back to the original string if it isn't a valid ISO date."""
    try:
        return date.fromisoformat(iso_date_str).strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        return iso_date_str


def calculate_financial_metrics(transactions: list) -> dict:
    revenue = sum(t["amount"] for t in transactions if t["type"] == "sale")
    expenses = sum(t["amount"] for t in transactions if t["type"] == "purchase")
    net_profit = revenue - expenses
    dates = [t["date"] for t in transactions] if transactions else [date.today().isoformat()]
    return {
        "total_revenue": round(revenue, 2),
        "total_expenses": round(expenses, 2),
        "net_profit": round(net_profit, 2),
        "profit_margin_pct": round((net_profit / revenue) * 100, 1) if revenue else 0,
        "transaction_count": len(transactions),
        "period_start": min(dates),
        "period_end": max(dates),
    }


def generate_summary_report(metrics: dict, business_name: str = "SHG Micro-Enterprise",
                             period_start: str = None, period_end: str = None) -> str:
    # TODO (Rajnandni): reshape this to mirror an actual Mudra/SHG loan
    # application's fields once you've seen a sample — this is a placeholder.
    #
    # period_start/period_end let a caller (e.g. app.py's week/month/custom
    # range picker) state the period explicitly, so the report always
    # reflects what was actually selected — not just the earliest/latest
    # transaction date that happened to fall inside it (metrics' own
    # period_start/period_end, used as the fallback here, can be narrower
    # than the selected range if there are gaps with no transactions).
    period_start = period_start or metrics['period_start']
    period_end = period_end or metrics['period_end']
    return f"""FINANCIAL HEALTH SUMMARY — {business_name}
Period: {_display_date(period_start)} to {_display_date(period_end)}

Total Revenue:        Rs. {metrics['total_revenue']}
Total Expenses:       Rs. {metrics['total_expenses']}
Net Profit:           Rs. {metrics['net_profit']}
Profit Margin:        {metrics['profit_margin_pct']}%
Transactions Logged:  {metrics['transaction_count']}
"""


if __name__ == "__main__":
    # quick manual test — run: python credit_exporter.py
    sample = [
        {"type": "sale", "amount": 800, "date": "2026-08-18"},
        {"type": "purchase", "amount": 180, "date": "2026-08-18"},
    ]
    m = calculate_financial_metrics(sample)
    print(generate_summary_report(m, "Test Tiffin Service"))