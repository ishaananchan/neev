"""
database.py — single SQLite data layer for Saheli.
Everyone imports from here instead of writing their own SQL.
DB file: saheli.db (created automatically on first run, gitignored).
"""

import sqlite3
from datetime import datetime, timedelta

DB_PATH = "saheli.db"


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # lets us access columns by name -> dict(row)
    return conn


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
    conn.commit()
    conn.close()


# ---------------- transactions ----------------

def add_transaction(date, type_, item, quantity, unit, unit_price, amount, category, notes=""):
    """INPUT: plain values matching schemas.TRANSACTION_SCHEMA_EXAMPLE. OUTPUT: new row id (int)."""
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


# ---------------- inventory ----------------

def add_inventory_item(item_name, quantity, unit, purchase_date, shelf_life_days, cost_per_unit=0):
    """INPUT: plain values matching schemas.INVENTORY_ITEM_SCHEMA_EXAMPLE. OUTPUT: new row id (int)."""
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


def get_inventory():
    """OUTPUT: list of dicts, each with a computed 'expiry_date' key added."""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM inventory ORDER BY purchase_date ASC").fetchall()
    conn.close()
    items = []
    for row in rows:
        item = dict(row)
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
