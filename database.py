"""
database.py — single SQLite data layer for Neev.
Everyone imports from here instead of writing their own SQL.
DB file: neev.db (created automatically on first run, gitignored).

BATCH TRACKING (FEFO): inventory is stored as individual purchase batches
in `inventory_batches` — every purchase/restock creates its own row instead
of merging into one aggregate row per item. Consumption (a sale's raw
materials, or undoing a purchase) draws down the earliest-expiring batch(es)
first (FEFO). `transaction_materials` records the actual cost basis
(`cost_per_unit`, a quantity-weighted average across whatever batches were
drawn from) at the moment each sale consumed stock, and
`transaction_material_batches` links each material-usage line back to the
exact batch(es) + quantities it drew from, so an edit/delete can restore
stock to precisely where it came from rather than fabricating a new batch.
"""

import sqlite3
from datetime import date, datetime, timedelta

DB_PATH = "neev.db"


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # lets us access columns by name -> dict(row)
    return conn


def normalize_name(name: str) -> str:
    """Normalizes an item/material name for consistent storage and display —
    trims whitespace and applies Title Case ('peanut butter' -> 'Peanut
    Butter'). Applied at every write path below, so a name is stored
    consistently regardless of how it was typed or transcribed. Matching
    stays case-insensitive (see find_inventory_item_by_name's LOWER()
    comparison), so this never affects whether two names are considered
    "the same" item — it only affects how the name looks."""
    return (name or "").strip().title()


def _table_exists(conn, name):
    return conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _column_exists(conn, table, column):
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    return column in cols


def _migrate_legacy_inventory(conn):
    """One-time migration for DBs created before batch tracking existed:
    the old `inventory` table (one aggregate row per item) gets copied into
    `inventory_batches` as a single starting batch per item, so existing
    stock isn't lost on upgrade. No-op if there's nothing to migrate."""
    if not _table_exists(conn, "inventory"):
        return
    already_migrated = conn.execute("SELECT COUNT(*) AS n FROM inventory_batches").fetchone()["n"]
    if already_migrated:
        return
    for row in conn.execute("SELECT * FROM inventory").fetchall():
        r = dict(row)
        if (r.get("quantity") or 0) <= 0:
            continue
        conn.execute(
            """INSERT INTO inventory_batches
               (item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (r["item_name"], r["quantity"], r.get("unit"), r["purchase_date"],
             r.get("shelf_life_days"), r.get("cost_per_unit"), datetime.now().isoformat()),
        )


def init_db():
    conn = get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            type TEXT NOT NULL,             -- 'purchase' or 'sale'
            item TEXT NOT NULL,
            quantity REAL,
            unit TEXT,
            unit_price REAL,
            amount REAL NOT NULL,
            category TEXT,                  -- raw_material / finished_good / labor / utility / other
            notes TEXT,
            inventory_batch_id INTEGER,     -- purchases only: the batch this purchase created
            created_at TEXT NOT NULL
        )
    """)
    # Legacy DBs won't have inventory_batch_id yet — add it if missing.
    if not _column_exists(conn, "transactions", "inventory_batch_id"):
        conn.execute("ALTER TABLE transactions ADD COLUMN inventory_batch_id INTEGER")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS inventory_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_name TEXT NOT NULL,
            quantity REAL NOT NULL,         -- remaining quantity in THIS batch
            unit TEXT,
            purchase_date TEXT NOT NULL,    -- ISO format YYYY-MM-DD
            shelf_life_days INTEGER,
            cost_per_unit REAL,
            created_at TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS transaction_materials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            quantity REAL NOT NULL,
            unit TEXT,
            cost_per_unit REAL,             -- weighted-avg cost basis AT THE TIME of consumption
            FOREIGN KEY (transaction_id) REFERENCES transactions(id)
        )
    """)
    if not _column_exists(conn, "transaction_materials", "cost_per_unit"):
        conn.execute("ALTER TABLE transaction_materials ADD COLUMN cost_per_unit REAL")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS transaction_material_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_material_id INTEGER NOT NULL,
            batch_id INTEGER,               -- which inventory_batches row this line drew from
            quantity REAL NOT NULL,
            cost_per_unit REAL NOT NULL,
            FOREIGN KEY (transaction_material_id) REFERENCES transaction_materials(id)
        )
    """)

    _migrate_legacy_inventory(conn)
    conn.commit()
    conn.close()


# ---------------- transactions ----------------

def add_transaction(date, type_, item, quantity, unit, unit_price, amount, category, notes="",
                     inventory_batch_id=None):
    """INPUT: plain values matching schemas.TRANSACTION_SCHEMA_EXAMPLE. OUTPUT: new row id (int).
    inventory_batch_id is set after the fact for purchases via
    update_transaction_inventory_batch — the batch doesn't exist yet when this
    transaction row is first inserted (see ledger_engine._apply_inventory_effect)."""
    item = normalize_name(item)
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO transactions
           (date, type, item, quantity, unit, unit_price, amount, category, notes, inventory_batch_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (date, type_, item, quantity, unit, unit_price, amount, category, notes, inventory_batch_id,
         datetime.now().isoformat()),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id


def update_transaction_inventory_batch(transaction_id, batch_id):
    """Links a purchase transaction to the specific inventory batch it created,
    so reversing/editing that purchase later can target that exact batch
    instead of guessing which one it was."""
    conn = get_connection()
    conn.execute("UPDATE transactions SET inventory_batch_id = ? WHERE id = ?", (batch_id, transaction_id))
    conn.commit()
    conn.close()


def get_transactions(start_date=None, end_date=None):
    """OUTPUT: list of dicts, most recent first. Filter by ISO date strings if given."""
    conn = get_connection()
    query = "SELECT * FROM transactions"
    params = []
    if start_date and end_date:
        query += " WHERE date BETWEEN ? AND ?"
        params = [start_date, end_date]
    query += " ORDER BY date DESC, id DESC"
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_transaction(transaction_id):
    """OUTPUT: single transaction dict, or None if it doesn't exist."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM transactions WHERE id = ?", (transaction_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_transaction(transaction_id, date, type_, item, quantity, unit, unit_price, amount, category, notes=""):
    """Overwrites all fields of an existing transaction. Does NOT touch inventory —
    that's handled one level up in ledger_engine.update_transaction(). Does NOT
    touch inventory_batch_id — ledger_engine re-links it via
    update_transaction_inventory_batch() after re-applying inventory effects."""
    item = normalize_name(item)
    conn = get_connection()
    conn.execute(
        """UPDATE transactions
           SET date=?, type=?, item=?, quantity=?, unit=?, unit_price=?, amount=?, category=?, notes=?
           WHERE id=?""",
        (date, type_, item, quantity, unit, unit_price, amount, category, notes, transaction_id),
    )
    conn.commit()
    conn.close()


def delete_transaction(transaction_id):
    """Deletes the transaction row and any linked material-usage rows (and
    their batch links). Does NOT touch inventory — that's handled one level
    up in ledger_engine.delete_transaction()."""
    conn = get_connection()
    conn.execute(
        """DELETE FROM transaction_material_batches
           WHERE transaction_material_id IN
                 (SELECT id FROM transaction_materials WHERE transaction_id = ?)""",
        (transaction_id,),
    )
    conn.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))
    conn.execute("DELETE FROM transaction_materials WHERE transaction_id = ?", (transaction_id,))
    conn.commit()
    conn.close()


# ---------------- transaction materials (raw materials consumed in a sale) ----------------

def add_transaction_material(transaction_id, item_name, quantity, unit="", cost_per_unit=0):
    """INPUT: one material-usage line, plus its cost basis at time of
    consumption. OUTPUT: new row id (int) — used to link batches via
    link_transaction_material_batch()."""
    item_name = normalize_name(item_name)
    conn = get_connection()
    cur = conn.execute(
        "INSERT INTO transaction_materials (transaction_id, item_name, quantity, unit, cost_per_unit) "
        "VALUES (?, ?, ?, ?, ?)",
        (transaction_id, item_name, quantity, unit, cost_per_unit),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id


def add_transaction_materials(transaction_id, materials: list):
    """INPUT: transaction_id + list of {"item": str, "quantity": number, "unit": str}.
    Kept for backward compatibility with any external caller — records lines
    WITHOUT a cost basis (cost_per_unit stays NULL, so calculate_margin falls
    back to current inventory cost for these). ledger_engine's own recording
    path uses add_transaction_material() (singular) instead, which does
    capture cost + batch links."""
    for m in materials:
        add_transaction_material(transaction_id, m["item"], m["quantity"], m.get("unit", ""), None)


def link_transaction_material_batch(transaction_material_id, batch_id, quantity, cost_per_unit):
    """Records that a material-usage line drew `quantity` from a specific
    inventory batch at `cost_per_unit` — used to restore stock to the exact
    right batch on edit/delete, and as an audit trail."""
    conn = get_connection()
    conn.execute(
        "INSERT INTO transaction_material_batches (transaction_material_id, batch_id, quantity, cost_per_unit) "
        "VALUES (?, ?, ?, ?)",
        (transaction_material_id, batch_id, quantity, cost_per_unit),
    )
    conn.commit()
    conn.close()


def get_transaction_material_batches(transaction_material_id):
    """OUTPUT: list of {"id","transaction_material_id","batch_id","quantity","cost_per_unit"} —
    the batch(es) a single material-usage line actually drew from."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM transaction_material_batches WHERE transaction_material_id = ?",
        (transaction_material_id,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def delete_transaction_material_batches(transaction_material_id):
    conn = get_connection()
    conn.execute(
        "DELETE FROM transaction_material_batches WHERE transaction_material_id = ?",
        (transaction_material_id,),
    )
    conn.commit()
    conn.close()


def get_transaction_materials(transaction_id):
    """OUTPUT: list of dicts — the raw materials logged as consumed by this
    transaction, including each line's stored cost_per_unit (the cost basis
    at the time it was consumed, if known — None for older rows recorded
    before cost tracking existed)."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM transaction_materials WHERE transaction_id = ?", (transaction_id,)
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_all_materials_used():
    """OUTPUT: list of dicts (id, date, item_name, quantity, unit, cost_per_unit),
    most recent first — every raw material consumed across all sales, joined
    against the parent transaction's date. `id` is the transaction_materials
    row id, used to edit/delete a single line. Used to render the 'Raw
    materials used' table."""
    conn = get_connection()
    rows = conn.execute(
        """SELECT tm.id AS id, t.date AS date, tm.item_name AS item_name,
                  tm.quantity AS quantity, tm.unit AS unit, tm.cost_per_unit AS cost_per_unit
           FROM transaction_materials tm
           JOIN transactions t ON t.id = tm.transaction_id
           ORDER BY t.date DESC, tm.id DESC"""
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_transaction_material(material_id):
    """OUTPUT: single transaction_materials row dict (id, transaction_id,
    item_name, quantity, unit, cost_per_unit), or None if it doesn't exist."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM transaction_materials WHERE id = ?", (material_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def update_transaction_material(material_id, item_name, quantity, unit="", cost_per_unit=None):
    """Overwrites one raw-material-usage line's item/quantity/unit, and its
    cost_per_unit if a new value is given (pass None to leave the stored
    cost untouched). Does NOT touch inventory — that's handled one level up
    in ledger_engine.update_material_usage()."""
    item_name = normalize_name(item_name)
    conn = get_connection()
    if cost_per_unit is None:
        conn.execute(
            "UPDATE transaction_materials SET item_name=?, quantity=?, unit=? WHERE id=?",
            (item_name, quantity, unit, material_id),
        )
    else:
        conn.execute(
            "UPDATE transaction_materials SET item_name=?, quantity=?, unit=?, cost_per_unit=? WHERE id=?",
            (item_name, quantity, unit, cost_per_unit, material_id),
        )
    conn.commit()
    conn.close()


def delete_single_transaction_material(material_id):
    """Deletes ONE raw-material-usage line and its batch links (unlike
    delete_transaction_materials, which clears every line for a whole
    transaction). Does NOT touch inventory — that's handled one level up in
    ledger_engine.delete_material_usage()."""
    conn = get_connection()
    conn.execute("DELETE FROM transaction_material_batches WHERE transaction_material_id = ?", (material_id,))
    conn.execute("DELETE FROM transaction_materials WHERE id = ?", (material_id,))
    conn.commit()
    conn.close()


def delete_transaction_materials(transaction_id):
    conn = get_connection()
    conn.execute(
        """DELETE FROM transaction_material_batches
           WHERE transaction_material_id IN
                 (SELECT id FROM transaction_materials WHERE transaction_id = ?)""",
        (transaction_id,),
    )
    conn.execute("DELETE FROM transaction_materials WHERE transaction_id = ?", (transaction_id,))
    conn.commit()
    conn.close()


# ---------------- inventory batches ----------------
# Each purchase/restock is its own row (a "batch") instead of one aggregate
# row per item — this is what makes FEFO consumption and per-batch expiry
# possible. `id` on a batch row is what app.py's Inventory tab edits/deletes.

def add_inventory_batch(item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit=0):
    """INPUT: plain values matching schemas.INVENTORY_ITEM_SCHEMA_EXAMPLE.
    Always creates a NEW batch row. OUTPUT: new row id (int)."""
    item_name = normalize_name(item_name)
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO inventory_batches
           (item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit, datetime.now().isoformat()),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id


# Backward-compatible alias — same contract as before (INPUT/OUTPUT unchanged),
# now backed by batches instead of one merged row.
add_inventory_item = add_inventory_batch


def get_inventory(include_depleted=False):
    """OUTPUT: list of dicts, each with a computed 'expiry_date' key added —
    one row PER BATCH (so the same item_name may appear more than once if
    it's been purchased more than once), ordered oldest-purchased first.

    By default, batches used down to ~0 are excluded — we keep the row (so
    cost_per_unit history isn't lost for margin calculations) but there's no
    reason to show a depleted batch in the Inventory tab. Pass
    include_depleted=True if you ever need the full history instead.
    """
    conn = get_connection()
    rows = conn.execute("SELECT * FROM inventory_batches ORDER BY purchase_date ASC, id ASC").fetchall()
    conn.close()
    items = []
    for row in rows:
        item = dict(row)
        if not include_depleted and (item["quantity"] or 0) <= 0:
            continue
        purchase = datetime.fromisoformat(item["purchase_date"])
        shelf_life = item["shelf_life_days"] or 0
        item["expiry_date"] = (purchase + timedelta(days=shelf_life)).date().isoformat()
        items.append(item)
    return items


def get_batches_for_item(item_name, include_depleted=False):
    """OUTPUT: list of batch dicts for one item (case-insensitive match),
    sorted FEFO — soonest expiry_date first. Each has a computed
    'expiry_date' key. Used by FEFO consumption (decrease_inventory_fefo)."""
    item_name = normalize_name(item_name)
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM inventory_batches WHERE LOWER(item_name) = LOWER(?) ORDER BY purchase_date ASC, id ASC",
        (item_name,),
    ).fetchall()
    conn.close()
    batches = []
    for row in rows:
        b = dict(row)
        if not include_depleted and (b["quantity"] or 0) <= 0:
            continue
        purchase = datetime.fromisoformat(b["purchase_date"])
        shelf_life = b["shelf_life_days"] or 0
        b["expiry_date"] = (purchase + timedelta(days=shelf_life)).date().isoformat()
        batches.append(b)
    batches.sort(key=lambda b: b["expiry_date"])
    return batches


def update_inventory_qty(item_id, new_qty):
    conn = get_connection()
    conn.execute("UPDATE inventory_batches SET quantity = ? WHERE id = ?", (new_qty, item_id))
    conn.commit()
    conn.close()


def update_inventory_item(item_id, item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit):
    """Direct edit of every field on one inventory BATCH row (used by the
    Inventory tab's edit action). This is a manual data-correction tool — it
    does NOT reverse or replay any past transaction's effect, it just
    overwrites the row as it stands today."""
    item_name = normalize_name(item_name)
    conn = get_connection()
    conn.execute(
        """UPDATE inventory_batches
           SET item_name=?, quantity=?, unit=?, purchase_date=?, shelf_life_days=?, cost_per_unit=?
           WHERE id=?""",
        (item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit, item_id),
    )
    conn.commit()
    conn.close()


def delete_inventory_item(item_id):
    """Deletes an inventory BATCH row entirely (used by the Inventory tab's
    delete action / bulk delete). Manual data-correction tool — does NOT
    reverse or replay any past transaction's effect."""
    conn = get_connection()
    conn.execute("DELETE FROM inventory_batches WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()


def find_inventory_item_by_name(item_name):
    """Case-insensitive lookup. OUTPUT: dict or None — an AGGREGATE across
    every batch of this item (same shape as the pre-batch-tracking version,
    so every existing caller checking total stock / a representative cost
    keeps working unchanged): quantity is the SUM across batches,
    cost_per_unit is the quantity-weighted average across batches, and
    purchase_date/shelf_life_days come from the most recently purchased
    batch. Returns None if the item has never been purchased or every
    batch is fully depleted."""
    batches = get_batches_for_item(item_name)
    if not batches:
        return None
    total_qty = sum(b["quantity"] for b in batches)
    total_cost = sum(b["quantity"] * (b.get("cost_per_unit") or 0) for b in batches)
    avg_cost = round(total_cost / total_qty, 4) if total_qty else 0
    most_recent = max(batches, key=lambda b: (b["purchase_date"], b["id"]))
    return {
        "id": most_recent["id"],
        "item_name": most_recent["item_name"],
        "quantity": round(total_qty, 4),
        "unit": most_recent.get("unit"),
        "purchase_date": most_recent["purchase_date"],
        "shelf_life_days": most_recent.get("shelf_life_days"),
        "cost_per_unit": avg_cost,
    }


def increase_inventory(item_name, quantity, unit="", purchase_date=None, shelf_life_days=None, cost_per_unit=None):
    """
    Adds `quantity` of item_name to inventory as a brand-new batch — used
    for genuine new purchases. (To restore stock to a batch it was
    previously drawn FROM — e.g. undoing a sale or an edit — use
    restore_batch_quantity()/decrement_batch_quantity() instead, which are
    batch-precise; this always creates a fresh batch.)
    OUTPUT: the new batch's row id, or None if quantity isn't positive.
    """
    if not quantity or quantity <= 0:
        return None
    item_name = normalize_name(item_name)
    purchase_date = purchase_date or date.today().isoformat()
    return add_inventory_batch(item_name, quantity, unit, purchase_date, shelf_life_days or 14, cost_per_unit or 0)


def decrease_inventory(item_name, quantity):
    """
    Removes `quantity` of item_name from inventory using FEFO (earliest-
    expiring batch first, spilling into the next batch if one isn't
    enough), floored at 0 overall. No-op if the item isn't in inventory at
    all. Thin wrapper over decrease_inventory_fefo() for callers that don't
    need per-batch detail back — see that function if you do (needed for
    cost-basis tracking and batch-precise reversal).
    """
    decrease_inventory_fefo(item_name, quantity)


def decrease_inventory_fefo(item_name, quantity):
    """
    Removes `quantity` of item_name from stock, drawing from the
    earliest-expiring batch(es) first (FEFO), splitting across batches if
    one alone doesn't cover it. Floored at 0 per batch (never goes negative).

    OUTPUT: list of {"batch_id", "quantity", "cost_per_unit"} — one entry
    per batch actually drawn from, in the order drawn. Empty list if the
    item has no stock. If `quantity` exceeds total available stock, only
    what's actually available is drawn (same "can't take more than exists"
    behavior as before).
    """
    if not quantity or quantity <= 0:
        return []
    batches = get_batches_for_item(item_name)
    remaining = quantity
    consumed = []
    conn = get_connection()
    for b in batches:
        if remaining <= 1e-9:
            break
        take = min(remaining, b["quantity"])
        if take <= 0:
            continue
        new_qty = round(b["quantity"] - take, 4)
        if new_qty < 1e-6:
            new_qty = 0
        conn.execute("UPDATE inventory_batches SET quantity = ? WHERE id = ?", (new_qty, b["id"]))
        consumed.append({"batch_id": b["id"], "quantity": round(take, 4), "cost_per_unit": b.get("cost_per_unit") or 0})
        remaining -= take
    conn.commit()
    conn.close()
    return consumed


def restore_batch_quantity(batch_id, quantity):
    """Adds `quantity` back to a SPECIFIC existing batch — the batch-precise
    counterpart to decrease_inventory_fefo, used to undo a sale's
    consumption (or a strict edit's released reservation) exactly where it
    came from, rather than fabricating a new batch. Silently no-ops if the
    batch no longer exists (e.g. it was since deleted from the Inventory tab)."""
    if not quantity or quantity <= 0 or batch_id is None:
        return
    conn = get_connection()
    conn.execute("UPDATE inventory_batches SET quantity = quantity + ? WHERE id = ?", (quantity, batch_id))
    conn.commit()
    conn.close()


def decrement_batch_quantity(batch_id, quantity):
    """Removes `quantity` from a SPECIFIC batch, floored at 0 — the
    batch-precise counterpart to restore_batch_quantity, used to undo a
    purchase transaction by shrinking exactly the batch it created. Silently
    no-ops if the batch no longer exists."""
    if not quantity or quantity <= 0 or batch_id is None:
        return
    conn = get_connection()
    row = conn.execute("SELECT quantity FROM inventory_batches WHERE id = ?", (batch_id,)).fetchone()
    if row is None:
        conn.close()
        return
    new_qty = row["quantity"] - quantity
    if new_qty < 1e-6:
        new_qty = 0
    conn.execute("UPDATE inventory_batches SET quantity = ? WHERE id = ?", (round(new_qty, 4), batch_id))
    conn.commit()
    conn.close()