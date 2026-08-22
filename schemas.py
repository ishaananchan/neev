"""
schemas.py — the single source of truth for data shapes used across Saheli.

This isn't enforced by code on purpose (keeps things simple for a 3-day
build) — it's a shared contract. If you need to change a field here,
message the team first, or someone else's module will silently break.
Treat this file as more authoritative than the Google Doc for anything
schema-related — the doc can drift, this file is what actually runs.
"""

TRANSACTION_SCHEMA_EXAMPLE = {
    "type": "purchase",          # "purchase" | "sale"
    "item": "flour",
    "quantity": 5,
    "unit": "kg",
    "unit_price": 36.0,
    "amount": 180.0,
    "category": "raw_material",  # raw_material | finished_good | labor | utility | other
}

INVENTORY_ITEM_SCHEMA_EXAMPLE = {
    "item_name": "flour",
    "quantity": 5,
    "unit": "kg",
    "purchase_date": "2026-08-20",   # ISO format, always
    "shelf_life_days": 30,
    "cost_per_unit": 36.0,
}

CREDIT_METRICS_SCHEMA_EXAMPLE = {
    "total_revenue": 12500.0,
    "total_expenses": 7200.0,
    "net_profit": 5300.0,
    "profit_margin_pct": 42.4,
    "transaction_count": 38,
    "period_start": "2026-06-01",
    "period_end": "2026-08-20",
}
