"""
ledger_engine.py — OWNER: Ishaan
Voice-first ledger & pricing engine.

CONTRACT — the only functions app.py should call:
    parse_voice_note(audio_bytes, filename) -> dict
        (passthrough to ai_connector.transcribe_and_parse_voice_note, see there
        for the exact return shape)
    calculate_margin(transaction: dict, labor_pct=10, utility_pct=5) -> dict
        (adds 'true_cost', 'true_margin', 'true_margin_pct' to the transaction)
    generate_invoice(sale_transactions: list[dict], customer_name="") -> str
        (plain-text micro-invoice)

Every function returns plain dicts / strings / lists — no custom classes —
so nobody else needs to import anything beyond these three names.
"""

from ai_connector import transcribe_and_parse_voice_note


def parse_voice_note(audio_bytes, filename="voice_note.wav"):
    return transcribe_and_parse_voice_note(audio_bytes, filename)


def calculate_margin(transaction: dict, labor_pct: float = 10, utility_pct: float = 5) -> dict:
    """
    Adds hidden-cost-adjusted margin to a 'sale' transaction dict.
    labor_pct / utility_pct are % of the sale amount added as hidden cost —
    tune these once you have real numbers from an SHG member.
    """
    amount = transaction.get("amount", 0)
    hidden_cost = amount * (labor_pct + utility_pct) / 100
    true_cost = transaction.get("unit_price", 0) * transaction.get("quantity", 0) + hidden_cost
    true_margin = amount - true_cost
    transaction["true_cost"] = round(true_cost, 2)
    transaction["true_margin"] = round(true_margin, 2)
    transaction["true_margin_pct"] = round((true_margin / amount) * 100, 1) if amount else 0
    return transaction


def generate_invoice(sale_transactions: list, customer_name: str = "Customer") -> str:
    """Returns a plain-text micro-invoice. Swap for a styled template if there's time."""
    lines = ["--- Saheli Invoice ---", f"To: {customer_name}", ""]
    total = 0
    for t in sale_transactions:
        lines.append(f"{t['item']} x{t.get('quantity', '?')} {t.get('unit', '')} — Rs.{t['amount']}")
        total += t["amount"]
    lines.append("")
    lines.append(f"TOTAL: Rs.{total}")
    return "\n".join(lines)


if __name__ == "__main__":
    # quick manual test — run: python ledger_engine.py
    sample = {"type": "sale", "item": "tiffin", "quantity": 10, "unit": "pcs",
              "unit_price": 80, "amount": 800, "category": "finished_good"}
    print(calculate_margin(sample))
    print(generate_invoice([sample], "Test Customer"))
