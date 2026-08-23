"""
ledger_engine.py — OWNER: Ishaan
Voice-first ledger & pricing engine — also the traffic controller between
transactions and inventory, so app.py never has to think about that wiring.

CONTRACT — the only functions app.py should call:
    parse_voice_note(audio_bytes, filename) -> dict
        (passthrough to ai_connector.transcribe_and_parse_voice_note, see there
        for the exact return shape — a "sale" transaction may include a
        "materials_used" list: [{"item","quantity","unit"}, ...])
    calculate_margin(transaction: dict, labor_pct=10, utility_pct=5) -> dict
        (adds 'true_cost', 'true_margin', 'true_margin_pct' to the transaction.
        For each entry in materials_used, uses that entry's own
        "cost_per_unit" if present — the actual cost basis at the time those
        materials were consumed — and only falls back to CURRENT inventory
        cost for entries that don't carry one (e.g. a fresh voice-note parse
        that hasn't been recorded yet). Plus labor_pct/utility_pct of the
        sale amount for hidden costs.)
    generate_invoice(sale_transactions: list[dict], customer_name="") -> str
        (plain-text micro-invoice)
    record_transaction(transaction: dict) -> int
        (saves a transaction AND applies its inventory effect — purchases add
        a new stock batch, sale materials_used draw down stock FEFO
        (earliest-expiring batch first) and the actual cost basis drawn from
        is stored against each material line. A sale's materials_used entry
        is dropped if it doesn't match anything ever purchased, or if that
        item is currently out of stock — and capped to whatever quantity IS
        in stock if the requested amount exceeds it. Use
        record_transaction_with_report instead if you need to know what got
        dropped/capped.)
    record_transaction_with_report(transaction: dict) -> (int, list[str], list[dict])
        (same as record_transaction, but also returns dropped_materials —
        names skipped for not matching a purchase / being out of stock — and
        capped_materials — [{"item","requested","used"}, ...] for materials
        whose logged quantity was reduced to match actual stock)
    update_transaction(transaction_id: int, transaction: dict) -> None
        (reverses the old inventory effect, saves the new field values, then
        re-applies inventory effects — omit "materials_used" in `transaction`
        to leave a sale's linked materials untouched)
    delete_transaction(transaction_id: int) -> None
        (reverses inventory effect, then deletes the row + linked materials)
    update_material_usage(material_id: int, item: str, quantity, unit="", strict=False) -> dict
        (edits ONE line of a sale's materials_used — e.g. from the "Raw
        materials used" table — keeping inventory correct. strict=False
        (default) keeps the old lenient behavior: quantity is capped to
        whatever's in stock. strict=True (used by the grouped per-sale
        editor) never caps — an out-of-range or unrecognized entry is
        rejected outright instead. See its own docstring for the exact
        return shape.)
    add_material_usage(transaction_id: int, item: str, quantity, unit="") -> dict
        (manually adds ONE NEW materials_used line to an existing sale —
        for correcting a voice-note that missed a raw material. Always
        strict: the item must match something actually purchased and the
        full quantity must currently be in stock, or nothing is added.
        See its own docstring for the exact return shape.)
    delete_material_usage(material_id: int) -> None
        (deletes ONE materials_used line and puts its quantity back into
        inventory — restored to the exact batch(es) it was drawn from where
        that's known — without touching the parent sale transaction)

Every function returns/accepts plain dicts / strings / lists — no custom
classes — so nobody else needs to import anything beyond these names.
"""

import difflib

import database
from ai_connector import transcribe_and_parse_voice_note

RESTOCKABLE_CATEGORIES = ("raw_material", "finished_good")

# How lenient the "did we actually purchase this?" name match is, on a 0-1
# scale (difflib.SequenceMatcher ratio). Lower = more forgiving of Hinglish
# transcription differences ("aata" vs "flour"), but more likely to conflate
# two genuinely different items.
MATERIAL_NAME_MATCH_CUTOFF = 0.6


def parse_voice_note(audio_bytes, filename="voice_note.wav"):
    return transcribe_and_parse_voice_note(audio_bytes, filename)


def calculate_margin(transaction: dict, labor_pct: float = 10, utility_pct: float = 5) -> dict:
    """
    Adds hidden-cost-adjusted margin to a 'sale' transaction dict.
    If the transaction has a 'materials_used' list, each material's cost
    comes from that entry's own "cost_per_unit" if present — this is the
    REAL cost basis at the moment those materials were actually consumed
    (see database.get_transaction_materials / _apply_inventory_effect),
    which is what keeps a sale's margin stable over time instead of
    silently drifting whenever current inventory cost changes later. Only
    falls back to a fresh current-inventory lookup for entries that don't
    carry a cost_per_unit yet (a brand-new voice-note parse that hasn't
    been recorded, or a pre-existing row from before cost tracking existed).
    labor_pct/utility_pct (of the sale amount) cover what materials can't:
    your time, gas/electricity. Tune the defaults once you have real numbers
    from an SHG member.
    """
    amount = transaction.get("amount", 0)
    materials = transaction.get("materials_used") or []

    material_cost = 0
    for m in materials:
        stored_cost = m.get("cost_per_unit")
        if stored_cost is not None:
            cost_per_unit = stored_cost
        else:
            inv_item = database.find_inventory_item_by_name(m["item"])
            cost_per_unit = inv_item["cost_per_unit"] if inv_item else 0
        material_cost += cost_per_unit * m.get("quantity", 0)

    hidden_cost = amount * (labor_pct + utility_pct) / 100
    true_cost = material_cost + hidden_cost
    true_margin = amount - true_cost
    transaction["true_cost"] = round(true_cost, 2)
    transaction["true_margin"] = round(true_margin, 2)
    transaction["true_margin_pct"] = round((true_margin / amount) * 100, 1) if amount else 0
    return transaction


def _resolve_material_name(item_name: str):
    """
    A sale's materials_used is voice-transcribed text and often names an
    ingredient slightly differently from how it was purchased ("aata" vs
    "flour", "wheat flour" vs "flour"). This matches `item_name` against
    everything that's actually been purchased (current inventory, including
    fully-used-up items) — first by an exact case-insensitive match, then by
    closest-name match — and returns the CANONICAL inventory item_name to
    use. Returns None if nothing purchased is a close enough match, which
    means the material was never purchased and should be dropped rather
    than silently created as a brand-new inventory item.
    """
    exact = database.find_inventory_item_by_name(item_name)
    if exact:
        return exact["item_name"]

    known_items = [i["item_name"] for i in database.get_inventory(include_depleted=True)]
    close = difflib.get_close_matches(item_name, known_items, n=1, cutoff=MATERIAL_NAME_MATCH_CUTOFF)
    return close[0] if close else None


def _consume_material_fefo(transaction_id, canonical_item, quantity, unit):
    """Internal: draws `quantity` of canonical_item from stock FEFO, records
    ONE transaction_materials row with the resulting quantity-weighted-
    average cost_per_unit as its cost basis, and links it to every batch
    actually drawn from (so it can be restored precisely later). Returns the
    new transaction_materials row id."""
    consumed = database.decrease_inventory_fefo(canonical_item, quantity)
    total_qty = sum(c["quantity"] for c in consumed)
    total_cost = sum(c["quantity"] * c["cost_per_unit"] for c in consumed)
    avg_cost = round(total_cost / total_qty, 4) if total_qty else 0

    tm_id = database.add_transaction_material(transaction_id, canonical_item, total_qty or quantity, unit, avg_cost)
    for c in consumed:
        database.link_transaction_material_batch(tm_id, c["batch_id"], c["quantity"], c["cost_per_unit"])
    return tm_id


def _release_material_reservation(material_row):
    """Internal: puts a transaction_materials row's quantity back into
    stock, restored to the exact batch(es) it was drawn from (via
    transaction_material_batches links) where that's known. Falls back to
    creating a fresh batch via increase_inventory for older rows recorded
    before batch links existed. Deletes the batch links afterward either way."""
    links = database.get_transaction_material_batches(material_row["id"])
    if links:
        for link in links:
            database.restore_batch_quantity(link["batch_id"], link["quantity"])
    else:
        database.increase_inventory(material_row["item_name"], material_row["quantity"], material_row.get("unit", ""))
    database.delete_transaction_material_batches(material_row["id"])


def _apply_inventory_effect(transaction_id, t: dict):
    """Internal: applies t's stock effect and records any materials_used link.

    Purchases: a new inventory batch is created (see database.increase_inventory)
    and linked back to this transaction (database.update_transaction_inventory_batch)
    so it can be targeted precisely on edit/delete.

    Sales: each materials_used entry is matched against something actually
    purchased via _resolve_material_name, then checked against what's
    CURRENTLY in stock for that item:
      - dropped entirely if nothing purchased matches the name, or if the
        matched item currently has zero quantity left
      - capped to whatever quantity IS currently in stock, if the requested
        amount exceeds it — a sale can never claim (or deduct, or log) more
        of something than has actually been purchased and not yet used
    Accepted materials are drawn FEFO (earliest-expiring batch first,
    spilling into the next batch if needed) and the resulting
    quantity-weighted-average cost is stored as that line's cost basis.

    Returns (dropped, capped):
      dropped — list of raw-material names skipped entirely (str)
      capped  — list of {"item", "requested", "used"} dicts, one per
                material whose logged quantity was reduced to match stock
    """
    if t["type"] == "purchase" and t.get("category") in RESTOCKABLE_CATEGORIES:
        batch_id = database.increase_inventory(
            t["item"], t.get("quantity") or 0, t.get("unit", ""),
            t.get("date"), t.get("shelf_life_days"), t.get("unit_price"),
        )
        if batch_id is not None:
            database.update_transaction_inventory_batch(transaction_id, batch_id)

    dropped = []
    capped = []
    materials = t.get("materials_used") or []
    if t["type"] == "sale" and materials:
        for m in materials:
            canonical = _resolve_material_name(m["item"])
            if not canonical:
                dropped.append(m["item"])
                continue

            inv_item = database.find_inventory_item_by_name(canonical)
            available = (inv_item["quantity"] if inv_item else 0) or 0
            requested = m.get("quantity", 0) or 0
            usable = min(requested, available)

            if usable <= 0:
                # matched a real purchased item, but nothing's left of it —
                # can't log usage of stock that doesn't exist
                dropped.append(m["item"])
                continue

            _consume_material_fefo(transaction_id, canonical, usable, m.get("unit", ""))
            if usable < requested:
                capped.append({"item": canonical, "requested": requested, "used": usable})

    return dropped, capped


def reverse_transaction_effects(transaction_id):
    """Undoes a transaction's inventory impact — always call before editing/deleting."""
    txn = database.get_transaction(transaction_id)
    if not txn:
        return
    if txn["type"] == "purchase" and txn.get("category") in RESTOCKABLE_CATEGORIES:
        if txn.get("inventory_batch_id"):
            # precise: shrink exactly the batch this purchase created
            database.decrement_batch_quantity(txn["inventory_batch_id"], txn.get("quantity") or 0)
        else:
            # fallback for rows recorded before batch linking existed
            database.decrease_inventory(txn["item"], txn.get("quantity") or 0)
    for m in database.get_transaction_materials(transaction_id):
        _release_material_reservation(m)


def record_transaction(t: dict) -> int:
    """Saves a new transaction and applies its inventory effect. Returns the new id.
    t["materials_used"], if present, should already be the full list to use —
    this is what parse_voice_note() returns for a sale, so the common path
    (voice note -> record_transaction) needs no extra work. See
    record_transaction_with_report() if you need to know about any
    materials_used entries that got skipped or capped for exceeding stock."""
    txn_id, _dropped, _capped = record_transaction_with_report(t)
    return txn_id


def record_transaction_with_report(t: dict):
    """Same as record_transaction(), but returns (new_id, dropped, capped):
      dropped — raw-material names from materials_used that didn't match
                anything purchased, or that are fully out of stock
      capped  — materials whose logged/deducted quantity was reduced to
                match what's actually available (see _apply_inventory_effect),
                each as {"item", "requested", "used"}
    """
    txn_id = database.add_transaction(
        t["date"], t["type"], t["item"], t.get("quantity"), t.get("unit"),
        t.get("unit_price"), t["amount"], t.get("category"), t.get("notes", ""),
    )
    dropped, capped = _apply_inventory_effect(txn_id, t)
    return txn_id, dropped, capped


def update_transaction(transaction_id: int, t: dict) -> None:
    """
    Overwrites a transaction's fields and keeps inventory correct.
    Omit "materials_used" from t to leave a sale's linked materials exactly
    as they were; pass a new list to replace them, or [] to clear them.
    """
    materials_to_apply = t.get("materials_used")
    if materials_to_apply is None:
        # caller didn't touch materials — snapshot what's linked NOW, before
        # reverse_transaction_effects()/delete wipe the transaction_materials rows
        materials_to_apply = [
            {"item": m["item_name"], "quantity": m["quantity"], "unit": m["unit"]}
            for m in database.get_transaction_materials(transaction_id)
        ]

    reverse_transaction_effects(transaction_id)
    database.delete_transaction_materials(transaction_id)

    database.update_transaction(
        transaction_id, t["date"], t["type"], t["item"], t.get("quantity"),
        t.get("unit"), t.get("unit_price"), t["amount"], t.get("category"), t.get("notes", ""),
    )
    t["materials_used"] = materials_to_apply
    _apply_inventory_effect(transaction_id, t)


def delete_transaction(transaction_id: int) -> None:
    """Reverses inventory effect, then deletes the transaction + linked materials."""
    reverse_transaction_effects(transaction_id)
    database.delete_transaction(transaction_id)


def update_material_usage(material_id: int, item: str, quantity: float, unit: str = "",
                           strict: bool = False) -> dict:
    """
    Edits ONE line of a sale's materials_used without touching the rest of
    that sale. Puts the old quantity back into inventory first — restored to
    the exact batch(es) it was originally drawn from, so availability
    reflects reality — then resolves `item` against what's actually been
    purchased and re-draws the new quantity FEFO, recording a fresh cost
    basis for it.

    strict=False (default — the historical/lenient path): the new quantity
        is capped to whatever's actually in stock, same rule as
        _apply_inventory_effect uses for the voice-note import.
    strict=True (used by the grouped per-sale "Raw materials used" editor,
        for manually correcting a voice-note mistake): quantity is NEVER
        capped — if it exceeds current stock, or is <= 0, the edit is
        rejected outright and nothing changes.

    Returns a dict:
      {"ok": True, "capped": False}                          — saved as typed
      {"ok": True, "capped": True, "requested": x, "used": y} — non-strict
          only: saved, but reduced to what's actually in stock
      {"ok": False, "error": "not_found"}      — material_id doesn't exist
      {"ok": False, "error": "not_purchased"}  — `item` doesn't match
          anything ever purchased (old reservation is left untouched)
      {"ok": False, "error": "out_of_stock"}   — non-strict only: `item`
          matched something purchased, but there's currently zero of it
          available (old reservation is left untouched)
      {"ok": False, "error": "invalid_quantity", "available": x} — strict
          only: quantity is <= 0, or more than `x` currently available
          (old reservation is left untouched)
    """
    old = database.get_transaction_material(material_id)
    if not old:
        return {"ok": False, "error": "not_found"}

    canonical = _resolve_material_name(item)
    if not canonical:
        return {"ok": False, "error": "not_purchased"}

    # release the old reservation first (back to its original batch(es)) so
    # availability reflects reality — but roll this back if the new
    # quantity can't be satisfied at all
    _release_material_reservation(old)

    inv_item = database.find_inventory_item_by_name(canonical)
    available = (inv_item["quantity"] if inv_item else 0) or 0

    def _rollback():
        # old's batch links are already deleted by _release_material_reservation,
        # so re-reserve via a fresh consume against the item's own prior stock
        _consume_material_fefo(old["transaction_id"], old["item_name"], old["quantity"], old.get("unit", ""))

    if strict:
        if quantity is None or quantity <= 0 or quantity > available:
            _rollback()
            return {"ok": False, "error": "invalid_quantity", "available": available}
        database.delete_single_transaction_material(material_id)
        _consume_material_fefo(old["transaction_id"], canonical, quantity, unit)
        return {"ok": True, "capped": False}

    usable = min(quantity, available)
    if usable <= 0:
        _rollback()
        return {"ok": False, "error": "out_of_stock"}

    database.delete_single_transaction_material(material_id)
    _consume_material_fefo(old["transaction_id"], canonical, usable, unit)

    if usable < quantity:
        return {"ok": True, "capped": True, "requested": quantity, "used": usable}
    return {"ok": True, "capped": False}


def add_material_usage(transaction_id: int, item: str, quantity: float, unit: str = "") -> dict:
    """
    Manually adds ONE NEW raw-material-usage line to an existing sale — for
    the grouped per-sale "Raw materials used" editor, to fix a voice note
    that missed logging a material. Unlike the voice-note import path
    (_apply_inventory_effect), this is always strict: it never drops
    silently and never caps — the item must resolve to something actually
    purchased AND the full requested quantity must currently be in stock,
    or nothing is added/deducted at all. Draws FEFO and records the
    resulting cost basis, same as the voice-note import path.

    Returns a dict:
      {"ok": True}
      {"ok": False, "error": "not_found"}         — transaction_id doesn't exist
      {"ok": False, "error": "not_purchased"}     — `item` doesn't match
          anything ever purchased
      {"ok": False, "error": "invalid_quantity", "available": x} —
          quantity is <= 0, or more than `x` currently available
    """
    if quantity is None or quantity <= 0:
        return {"ok": False, "error": "invalid_quantity", "available": 0}

    txn = database.get_transaction(transaction_id)
    if not txn:
        return {"ok": False, "error": "not_found"}

    canonical = _resolve_material_name(item)
    if not canonical:
        return {"ok": False, "error": "not_purchased"}

    inv_item = database.find_inventory_item_by_name(canonical)
    available = (inv_item["quantity"] if inv_item else 0) or 0
    if quantity > available:
        return {"ok": False, "error": "invalid_quantity", "available": available}

    _consume_material_fefo(transaction_id, canonical, quantity, unit)
    return {"ok": True}


def delete_material_usage(material_id: int) -> None:
    """Deletes ONE materials_used line and puts its quantity back into
    inventory — restored to the exact batch(es) it was drawn from where
    known — the parent sale transaction itself is left untouched."""
    old = database.get_transaction_material(material_id)
    if not old:
        return
    _release_material_reservation(old)
    database.delete_single_transaction_material(material_id)


def generate_invoice(sale_transactions: list, customer_name: str = "Customer") -> str:
    """Returns a plain-text micro-invoice. Swap for a styled template if there's time."""
    lines = ["--- Neev Invoice ---", f"To: {customer_name}", ""]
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