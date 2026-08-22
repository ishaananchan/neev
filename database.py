"""
database.py — single SQLite data layer for Neev.
Everyone imports from here instead of writing their own SQL.
DB file: neev.db (created automatically on first run, gitignored).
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
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS inventory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_name TEXT NOT NULL,
            quantity REAL NOT NULL,
            unit TEXT,
            purchase_date TEXT NOT NULL,    -- ISO format YYYY-MM-DD
            shelf_life_days INTEGER,
            cost_per_unit REAL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS transaction_materials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            quantity REAL NOT NULL,
            unit TEXT,
            FOREIGN KEY (transaction_id) REFERENCES transactions(id)
        )
    """)
    conn.commit()
    conn.close()


# ---------------- transactions ----------------

def add_transaction(date, type_, item, quantity, unit, unit_price, amount, category, notes=""):
    """INPUT: plain values matching schemas.TRANSACTION_SCHEMA_EXAMPLE. OUTPUT: new row id (int)."""
    item = normalize_name(item)
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO transactions
           (date, type, item, quantity, unit, unit_price, amount, category, notes, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (date, type_, item, quantity, unit, unit_price, amount, category, notes,
         datetime.now().isoformat()),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id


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
    that's handled one level up in ledger_engine.update_transaction()."""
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
    """Deletes the transaction row and any linked material-usage rows.
    Does NOT touch inventory — that's handled one level up in
    ledger_engine.delete_transaction()."""
    conn = get_connection()
    conn.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))
    conn.execute("DELETE FROM transaction_materials WHERE transaction_id = ?", (transaction_id,))
    conn.commit()
    conn.close()


# ---------------- transaction materials (raw materials consumed in a sale) ----------------

def add_transaction_materials(transaction_id, materials: list):
    """INPUT: transaction_id + list of {"item": str, "quantity": number, "unit": str}."""
    conn = get_connection()
    for m in materials:
        conn.execute(
            "INSERT INTO transaction_materials (transaction_id, item_name, quantity, unit) VALUES (?, ?, ?, ?)",
            (transaction_id, normalize_name(m["item"]), m["quantity"], m.get("unit", "")),
        )
    conn.commit()
    conn.close()


def get_transaction_materials(transaction_id):
    """OUTPUT: list of dicts — the raw materials logged as consumed by this transaction."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM transaction_materials WHERE transaction_id = ?", (transaction_id,)
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_all_materials_used():
    """OUTPUT: list of dicts (id, date, item_name, quantity, unit), most recent
    first — every raw material consumed across all sales, joined against the
    parent transaction's date. `id` is the transaction_materials row id, used
    to edit/delete a single line. Used to render the 'Raw materials used' table."""
    conn = get_connection()
    rows = conn.execute(
        """SELECT tm.id AS id, t.date AS date, tm.item_name AS item_name,
                  tm.quantity AS quantity, tm.unit AS unit
           FROM transaction_materials tm
           JOIN transactions t ON t.id = tm.transaction_id
           ORDER BY t.date DESC, tm.id DESC"""
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_transaction_material(material_id):
    """OUTPUT: single transaction_materials row dict (id, transaction_id,
    item_name, quantity, unit), or None if it doesn't exist."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM transaction_materials WHERE id = ?", (material_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def update_transaction_material(material_id, item_name, quantity, unit=""):
    """Overwrites one raw-material-usage line. Does NOT touch inventory —
    that's handled one level up in ledger_engine.update_material_usage()."""
    item_name = normalize_name(item_name)
    conn = get_connection()
    conn.execute(
        "UPDATE transaction_materials SET item_name=?, quantity=?, unit=? WHERE id=?",
        (item_name, quantity, unit, material_id),
    )
    conn.commit()
    conn.close()


def delete_single_transaction_material(material_id):
    """Deletes ONE raw-material-usage line (unlike delete_transaction_materials,
    which clears every line for a whole transaction). Does NOT touch inventory —
    that's handled one level up in ledger_engine.delete_material_usage()."""
    conn = get_connection()
    conn.execute("DELETE FROM transaction_materials WHERE id = ?", (material_id,))
    conn.commit()
    conn.close()


def delete_transaction_materials(transaction_id):
    conn = get_connection()
    conn.execute("DELETE FROM transaction_materials WHERE transaction_id = ?", (transaction_id,))
    conn.commit()
    conn.close()


# ---------------- inventory ----------------

def add_inventory_item(item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit=0):
    """INPUT: plain values matching schemas.INVENTORY_ITEM_SCHEMA_EXAMPLE. OUTPUT: new row id (int)."""
    item_name = normalize_name(item_name)
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO inventory
           (item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id


def get_inventory(include_depleted=False):
    """OUTPUT: list of dicts, each with a computed 'expiry_date' key added.

    By default, items whose quantity has been used/deleted down to ~0 are
    excluded — we keep the row in the table (so cost_per_unit history isn't
    lost for margin calculations) but there's no reason to show a depleted
    item in the Inventory tab. Pass include_depleted=True if you ever need
    the full history instead.
    """
    conn = get_connection()
    rows = conn.execute("SELECT * FROM inventory ORDER BY purchase_date ASC").fetchall()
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


def update_inventory_qty(item_id, new_qty):
    conn = get_connection()
    conn.execute("UPDATE inventory SET quantity = ? WHERE id = ?", (new_qty, item_id))
    conn.commit()
    conn.close()


def update_inventory_item(item_id, item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit):
    """Direct edit of every field on one inventory row (used by the Inventory
    tab's edit action). This is a manual data-correction tool — it does NOT
    reverse or replay any past transaction's effect, it just overwrites the
    row as it stands today."""
    item_name = normalize_name(item_name)
    conn = get_connection()
    conn.execute(
        """UPDATE inventory
           SET item_name=?, quantity=?, unit=?, purchase_date=?, shelf_life_days=?, cost_per_unit=?
           WHERE id=?""",
        (item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit, item_id),
    )
    conn.commit()
    conn.close()


def delete_inventory_item(item_id):
    """Deletes an inventory row entirely (used by the Inventory tab's delete
    action / bulk delete). Manual data-correction tool — does NOT reverse or
    replay any past transaction's effect."""
    conn = get_connection()
    conn.execute("DELETE FROM inventory WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()


def find_inventory_item_by_name(item_name):
    """Case-insensitive lookup. OUTPUT: dict or None."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM inventory WHERE LOWER(item_name) = LOWER(?)", (item_name,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def increase_inventory(item_name, quantity, unit="", purchase_date=None, shelf_life_days=None, cost_per_unit=None):
    """
    Adds `quantity` of item_name to inventory — creates the row if it's new,
    otherwise bumps the existing quantity. Used for: new purchases, and
    putting material back when a sale is edited or deleted.

    NOTE (simplification): if the item already exists, unit/purchase_date/
    shelf_life/cost are refreshed to this call's values rather than tracking
    separate batches — fine for a 3-day build, just means "days until expiry"
    reflects the most recent batch, not the oldest one (FEFO tracking would
    need a batches table — worth mentioning as a stretch goal, not a Day-1 fix).
    """
    item_name = normalize_name(item_name)
    purchase_date = purchase_date or date.today().isoformat()
    existing = find_inventory_item_by_name(item_name)
    conn = get_connection()
    if existing:
        conn.execute(
            """UPDATE inventory
               SET quantity = quantity + ?,
                   unit = COALESCE(NULLIF(?, ''), unit),
                   purchase_date = ?,
                   shelf_life_days = COALESCE(?, shelf_life_days),
                   cost_per_unit = COALESCE(?, cost_per_unit)
               WHERE id = ?""",
            (quantity, unit, purchase_date, shelf_life_days, cost_per_unit, existing["id"]),
        )
    else:
        conn.execute(
            """INSERT INTO inventory (item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (item_name, quantity, unit, purchase_date, shelf_life_days or 14, cost_per_unit or 0),
        )
    conn.commit()
    conn.close()


def decrease_inventory(item_name, quantity):
    """
    Removes `quantity` of item_name from inventory, floored at 0. Used for:
    raw materials consumed in a sale, and undoing a purchase on edit/delete.
    No-op if the item isn't in inventory at all (nothing to remove).
    """
    existing = find_inventory_item_by_name(item_name)
    if not existing:
        return
    new_qty = existing["quantity"] - quantity
    if new_qty < 1e-6:  # clamp float residue (and negatives) to a clean zero
        new_qty = 0
    new_qty = round(new_qty, 4)
    conn = get_connection()
    conn.execute("UPDATE inventory SET quantity = ? WHERE id = ?", (new_qty, existing["id"]))
    conn.commit()
    conn.close()