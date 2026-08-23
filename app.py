"""
app.py — Neev main Streamlit UI. OWNER: Ishaan (integration)
Run with: streamlit run app.py

This file should stay thin — it wires the UI to the four modules below.
Actual logic lives in ledger_engine.py / waste_optimizer.py / credit_exporter.py
so all three of you can edit your own file without touching this one.
"""

from datetime import date, timedelta

import streamlit as st

import credit_exporter
import database
import ledger_engine
import waste_optimizer

database.init_db()

st.set_page_config(page_title="Neev", page_icon="🛍️", layout="wide")
st.title("Neev — Your Micro-Enterprise Copilot")

for key in (
    "editing_txn_id", "confirm_delete_id",
    "editing_inv_id", "confirm_delete_inv_id",
    "editing_material_id", "confirm_delete_material_id",
):
    if key not in st.session_state:
        st.session_state[key] = None

TXN_TYPES = ["purchase", "sale"]
TXN_CATEGORIES = ["raw_material", "finished_good", "labor", "utility", "other"]


def _display_label(value: str) -> str:
    """Turns a stored snake_case/lowercase value like 'raw_material' or
    'purchase' into a properly capitalized label for display: 'Raw Material',
    'Purchase'. The underlying stored value (used for DB writes/comparisons)
    is never touched — this is purely how it's shown to the person."""
    if not value:
        return ""
    return value.replace("_", " ").title()


def _display_date(iso_date_str: str) -> str:
    """Formats a stored ISO 'YYYY-MM-DD' date string as DD/MM/YYYY for
    display. Storage, sorting, and date-range filtering all stay on the ISO
    format everywhere else in the app (database.py's queries and
    date.fromisoformat() calls rely on it) — this only changes how a date
    looks on screen. Returns the original string unchanged if it isn't a
    valid ISO date, so unexpected input is visible rather than crashing."""
    if not iso_date_str:
        return ""
    try:
        return date.fromisoformat(iso_date_str).strftime("%d/%m/%Y")
    except ValueError:
        return iso_date_str


def _flash(message, kind="warning"):
    """Queues a message to show AFTER the next rerun. Needed because a
    st.warning()/st.error() called right before st.rerun() never actually
    renders — the script restarts before the person sees it."""
    st.session_state.setdefault("flash_messages", []).append((kind, message))


def _render_flash_messages():
    for kind, message in st.session_state.get("flash_messages", []):
        getattr(st, kind)(message)
    st.session_state["flash_messages"] = []


@st.cache_data(show_spinner="Checking for items about to expire...")
def _cached_expiry_recipe_alerts(inventory_snapshot):
    """Wraps waste_optimizer.check_expiry_recipe_alerts with Streamlit's
    cache, keyed on the inventory data itself. Streamlit reruns this whole
    script on ANY interaction anywhere in the app, and this function makes
    2+ AI calls (classification + a recipe call per triggered item) — without
    caching it'd silently re-fire on every unrelated click and burn through
    the Groq free tier. Because the cache key is the inventory content, it
    only actually recomputes when inventory has genuinely changed (a new
    purchase, a sale consuming stock, an edit, etc.), which is exactly when
    the answer could be different anyway."""
    return waste_optimizer.check_expiry_recipe_alerts(inventory_snapshot)


# ---------------- shared: row selection + bulk delete ----------------
# Used by all three tables (Ledger, Inventory, Raw materials used) so each
# offers the same interaction: a checkbox per row to select several, a
# "Delete selected" bar that shows up once 1+ are checked, plus individual
# per-row Edit/Delete in the ⋮ menu. Bulk action is delete-only by design —
# editing many rows at once isn't offered, only single-row edit.

def _selected_ids(items, id_field, sel_prefix):
    return [it[id_field] for it in items if st.session_state.get(f"{sel_prefix}{it[id_field]}")]


def _clear_selection(items, id_field, sel_prefix):
    for it in items:
        st.session_state.pop(f"{sel_prefix}{it[id_field]}", None)


def _select_all_handler(items, id_field, sel_prefix, select_all_key):
    def handler():
        val = st.session_state[select_all_key]
        for it in items:
            st.session_state[f"{sel_prefix}{it[id_field]}"] = val
    return handler


def render_bulk_delete_bar(items, id_field, sel_prefix, delete_fn, noun, confirm_flag_key):
    selected = _selected_ids(items, id_field, sel_prefix)
    if not selected:
        return
    if st.session_state.get(confirm_flag_key):
        st.error(f"Delete {len(selected)} selected {noun}? This cannot be undone.")
        yc, nc = st.columns(2)
        if yc.button(f"Yes, delete {len(selected)}", key=f"{confirm_flag_key}_yes"):
            for i in selected:
                delete_fn(i)
            _clear_selection(items, id_field, sel_prefix)
            st.session_state[confirm_flag_key] = False
            st.rerun()
        if nc.button("Cancel", key=f"{confirm_flag_key}_no"):
            st.session_state[confirm_flag_key] = False
            st.rerun()
    else:
        st.info(f"{len(selected)} {noun} selected.")
        if st.button(f"Delete selected ({len(selected)})", key=f"{confirm_flag_key}_trigger"):
            st.session_state[confirm_flag_key] = True
            st.rerun()


# ---------------- Ledger (transactions) ----------------

def _recalc_amount(qty_key, price_key, amount_key):
    """Keep amount = quantity * unit_price whenever quantity or price changes."""
    qty = st.session_state.get(qty_key) or 0
    price = st.session_state.get(price_key) or 0
    st.session_state[amount_key] = round(qty * price, 2)


def _recalc_price(qty_key, price_key, amount_key):
    """Keep unit_price = amount / quantity whenever amount changes."""
    qty = st.session_state.get(qty_key) or 0
    amount = st.session_state.get(amount_key) or 0
    if qty:
        st.session_state[price_key] = round(amount / qty, 2)


def render_transaction_edit_form(t):
    """Inline editor shown in place of a row when editing it.

    Deliberately NOT an st.form: quantity/unit price/amount need to
    live-recalculate against each other as the user types, and widgets
    inside an st.form only report their value (and fire on_change) once
    the whole form is submitted — so a form can't do live cross-field math.
    """
    qty_key = f"edit_qty_{t['id']}"
    price_key = f"edit_price_{t['id']}"
    amount_key = f"edit_amount_{t['id']}"
    shelf_key = f"edit_shelf_{t['id']}"

    st.session_state.setdefault(qty_key, float(t.get("quantity") or 0))
    st.session_state.setdefault(price_key, float(t.get("unit_price") or 0))
    st.session_state.setdefault(amount_key, float(t.get("amount") or 0))
    existing_inv = database.find_inventory_item_by_name(t["item"])
    st.session_state.setdefault(shelf_key, int((existing_inv or {}).get("shelf_life_days") or 30))

    c1, c2, c3 = st.columns(3)
    new_type = c1.selectbox(
        "Type", TXN_TYPES, index=TXN_TYPES.index(t["type"]), key=f"edit_type_{t['id']}",
        format_func=_display_label,
    )
    new_item = c2.text_input("Item", _display_label(t["item"]), key=f"edit_item_{t['id']}")
    new_category = c3.selectbox(
        "Category", TXN_CATEGORIES,
        index=TXN_CATEGORIES.index(t.get("category")) if t.get("category") in TXN_CATEGORIES else 0,
        key=f"edit_cat_{t['id']}",
        format_func=_display_label,
    )

    c4, c5, c6, c7 = st.columns(4)
    c4.number_input(
        "Quantity", key=qty_key,
        on_change=_recalc_amount, args=(qty_key, price_key, amount_key),
    )
    new_unit = c5.text_input("Unit", t.get("unit") or "", key=f"edit_unit_{t['id']}")
    c6.number_input(
        "Unit Price (Rs.)", key=price_key,
        on_change=_recalc_amount, args=(qty_key, price_key, amount_key),
    )
    c7.number_input(
        "Amount (Rs.)", key=amount_key,
        on_change=_recalc_price, args=(qty_key, price_key, amount_key),
    )
    st.caption("Editing quantity or unit price recalculates amount; editing amount recalculates unit price.")

    is_restockable_purchase = new_type == "purchase" and new_category in ("raw_material", "finished_good")
    if is_restockable_purchase:
        st.number_input(
            "Shelf Life (Days)", key=shelf_key, min_value=0, step=1,
            help="Used to flag this item as expiring soon in the Inventory & Waste Management tab. "
                 "Pre-filled from the AI's original estimate for this item, if any.",
        )

    st.caption(
        "Note: editing here doesn't change which raw materials this sale used "
        "(if any) — edit or delete those directly in the Raw materials used table below."
    )

    def _clear_edit_state():
        for k in (qty_key, price_key, amount_key, shelf_key):
            st.session_state.pop(k, None)

    save_col, cancel_col = st.columns([1, 1])
    if save_col.button("Save changes", key=f"save_{t['id']}", use_container_width=True):
        updated = {
            "date": t["date"], "type": new_type, "item": new_item,
            "quantity": st.session_state[qty_key], "unit": new_unit,
            "unit_price": st.session_state[price_key],
            "amount": st.session_state[amount_key],
            "category": new_category, "notes": t.get("notes", ""),
        }
        if is_restockable_purchase:
            updated["shelf_life_days"] = st.session_state[shelf_key]
        ledger_engine.update_transaction(t["id"], updated)
        _clear_edit_state()
        st.session_state.editing_txn_id = None
        st.rerun()
    if cancel_col.button("Cancel", key=f"cancel_{t['id']}", use_container_width=True):
        _clear_edit_state()
        st.session_state.editing_txn_id = None
        st.rerun()


def render_transaction_row(t):
    """One ledger row: a select checkbox, the fields, and a ⋮ menu for edit/delete."""
    cols = st.columns([0.4, 1.0, 0.8, 1.5, 0.7, 0.6, 0.9, 0.9, 1.1, 0.4])
    cols[0].checkbox(" ", key=f"sel_txn_{t['id']}", label_visibility="collapsed")
    cols[1].write(_display_date(t["date"]))
    cols[2].write(_display_label(t["type"]))
    cols[3].write(_display_label(t["item"]))
    cols[4].write(t.get("quantity", ""))
    cols[5].write(t.get("unit", ""))
    cols[6].write(f"Rs.{t.get('unit_price', 0)}")
    cols[7].write(f"Rs.{t.get('amount', 0)}")
    cols[8].write(_display_label(t.get("category", "")))

    with cols[9].popover("⋮"):
        if st.session_state.confirm_delete_id == t["id"]:
            st.warning("Delete this transaction? This also undoes its inventory effect.")
            yes_col, no_col = st.columns(2)
            if yes_col.button("Yes, delete", key=f"confirm_del_{t['id']}"):
                ledger_engine.delete_transaction(t["id"])
                st.session_state.confirm_delete_id = None
                st.rerun()
            if no_col.button("Cancel", key=f"cancel_del_{t['id']}"):
                st.session_state.confirm_delete_id = None
                st.rerun()
        else:
            if st.button("Edit", key=f"edit_{t['id']}", use_container_width=True):
                st.session_state.editing_txn_id = t["id"]
                st.rerun()
            if st.button("Delete", key=f"del_{t['id']}", use_container_width=True):
                st.session_state.confirm_delete_id = t["id"]
                st.rerun()


# ---------------- Inventory ----------------

def render_inventory_edit_row(item):
    """Inline editor for one inventory row. This is a direct field-level
    correction tool (no transaction to reverse/replay — inventory rows are
    aggregated stock, not a single purchase)."""
    st.markdown(f"**Editing inventory: {item['item_name']}**")
    c1, c2, c3 = st.columns(3)
    new_name = c1.text_input("Item Name", _display_label(item["item_name"]), key=f"inv_name_{item['id']}")
    new_qty = c2.number_input("Quantity", value=float(item.get("quantity") or 0), key=f"inv_qty_{item['id']}")
    new_unit = c3.text_input("Unit", item.get("unit") or "", key=f"inv_unit_{item['id']}")

    c4, c5, c6 = st.columns(3)
    new_purchase_date = c4.date_input(
        "Purchase Date", date.fromisoformat(item["purchase_date"]),
        format="DD/MM/YYYY", key=f"inv_pdate_{item['id']}",
    )
    new_shelf_life = c5.number_input(
        "Shelf Life (Days)", value=int(item.get("shelf_life_days") or 0),
        min_value=0, step=1, key=f"inv_shelf_{item['id']}",
    )
    new_cost = c6.number_input(
        "Cost Per Unit (Rs.)", value=float(item.get("cost_per_unit") or 0), key=f"inv_cost_{item['id']}"
    )

    save_col, cancel_col = st.columns(2)
    if save_col.button("Save changes", key=f"inv_save_{item['id']}", use_container_width=True):
        database.update_inventory_item(
            item["id"], new_name, new_qty, new_unit, new_purchase_date.isoformat(), new_shelf_life, new_cost,
        )
        st.session_state.editing_inv_id = None
        st.rerun()
    if cancel_col.button("Cancel", key=f"inv_cancel_{item['id']}", use_container_width=True):
        st.session_state.editing_inv_id = None
        st.rerun()


def render_inventory_row(item):
    cols = st.columns([0.4, 1.6, 0.7, 0.6, 1.1, 1.0, 1.0, 1.1, 0.4])
    cols[0].checkbox(" ", key=f"sel_inv_{item['id']}", label_visibility="collapsed")
    cols[1].write(_display_label(item["item_name"]))
    cols[2].write(item.get("quantity", ""))
    cols[3].write(item.get("unit", ""))
    cols[4].write(_display_date(item.get("purchase_date", "")))
    cols[5].write(item.get("shelf_life_days", ""))
    cols[6].write(f"Rs.{item.get('cost_per_unit', 0)}")
    cols[7].write(_display_date(item.get("expiry_date", "")))

    with cols[8].popover("⋮"):
        if st.session_state.confirm_delete_inv_id == item["id"]:
            st.warning("Delete this inventory item? This does not undo any past transactions.")
            yes_col, no_col = st.columns(2)
            if yes_col.button("Yes, delete", key=f"inv_confirm_del_{item['id']}"):
                database.delete_inventory_item(item["id"])
                st.session_state.confirm_delete_inv_id = None
                st.rerun()
            if no_col.button("Cancel", key=f"inv_cancel_del_{item['id']}"):
                st.session_state.confirm_delete_inv_id = None
                st.rerun()
        else:
            if st.button("Edit", key=f"inv_edit_{item['id']}", use_container_width=True):
                st.session_state.editing_inv_id = item["id"]
                st.rerun()
            if st.button("Delete", key=f"inv_del_{item['id']}", use_container_width=True):
                st.session_state.confirm_delete_inv_id = item["id"]
                st.rerun()


# ---------------- Raw materials used ----------------

def _invalid_entry_message(result, item_label, unit_label=""):
    """Turns an add_material_usage/update_material_usage(strict=True)
    failure dict into one 'Invalid entry' message for the person."""
    error = result.get("error")
    if error == "not_found":
        return "That line no longer exists."
    if error == "not_purchased":
        return f"Invalid entry — '{item_label}' doesn't match anything ever purchased."
    if error == "invalid_quantity":
        available = result.get("available", 0)
        if available:
            return (
                f"Invalid entry — only {available} {unit_label} of '{item_label}' "
                "is currently in stock."
            )
        return f"Invalid entry — '{item_label}' has nothing left in stock right now."
    return "Invalid entry — couldn't save that."


def render_material_edit_row(m, sale_date=None):
    """Inline editor for one raw-material-usage line, nested inside its
    parent sale's expander. Item/qty/unit are editable; the sale date
    belongs to the parent transaction so it's shown, not edited. Uses
    strict validation — an edit that names something never purchased, or
    asks for more than is currently in stock, is rejected outright
    ('Invalid entry') rather than silently capped, so mistakes made here
    (vs. the voice-note path) are caught immediately."""
    if sale_date is None:
        parent = database.get_transaction(m["transaction_id"])
        sale_date = parent["date"] if parent else ""
    st.caption(f"Sale date: {_display_date(sale_date)} (not editable here — tied to the sale transaction)")
    c1, c2, c3 = st.columns(3)
    new_item = c1.text_input("Item", _display_label(m["item_name"]), key=f"mat_item_{m['id']}")
    new_qty = c2.number_input("Qty", value=float(m.get("quantity") or 0), key=f"mat_qty_{m['id']}")
    new_unit = c3.text_input("Unit", m.get("unit") or "", key=f"mat_unit_{m['id']}")

    save_col, cancel_col = st.columns(2)
    if save_col.button("Save changes", key=f"mat_save_{m['id']}", use_container_width=True):
        if not new_item.strip() or new_qty <= 0:
            st.error("Invalid entry — enter an item name and a quantity greater than zero.")
        else:
            result = ledger_engine.update_material_usage(
                m["id"], new_item.strip(), new_qty, new_unit, strict=True
            )
            if not result["ok"]:
                st.error(_invalid_entry_message(result, new_item.strip(), new_unit))
            else:
                st.session_state.editing_material_id = None
                st.rerun()
    if cancel_col.button("Cancel", key=f"mat_cancel_{m['id']}", use_container_width=True):
        st.session_state.editing_material_id = None
        st.rerun()


def render_material_row(m):
    """One raw-material-usage row, nested inside its parent sale's expander
    (no date/checkbox column — that's the parent sale's, shown once above)."""
    cols = st.columns([1.8, 0.8, 0.8, 0.4])
    cols[0].write(_display_label(m["item_name"]))
    cols[1].write(m.get("quantity", ""))
    cols[2].write(m.get("unit", ""))

    with cols[3].popover("⋮"):
        if st.session_state.confirm_delete_material_id == m["id"]:
            st.warning("Delete this raw-material usage line? Its quantity goes back into inventory.")
            yes_col, no_col = st.columns(2)
            if yes_col.button("Yes, delete", key=f"mat_confirm_del_{m['id']}"):
                ledger_engine.delete_material_usage(m["id"])
                st.session_state.confirm_delete_material_id = None
                st.rerun()
            if no_col.button("Cancel", key=f"mat_cancel_del_{m['id']}"):
                st.session_state.confirm_delete_material_id = None
                st.rerun()
        else:
            if st.button("Edit", key=f"mat_edit_{m['id']}", use_container_width=True):
                st.session_state.editing_material_id = m["id"]
                st.rerun()
            if st.button("Delete", key=f"mat_del_{m['id']}", use_container_width=True):
                st.session_state.confirm_delete_material_id = m["id"]
                st.rerun()


def render_add_material_form(sale_txn):
    """Form to manually add ONE new raw-material line to a sale — e.g. to
    fix a voice note that missed an ingredient. Always strict: an item that
    was never purchased, or a quantity beyond what's currently in stock, is
    rejected as 'Invalid entry' rather than partially applied."""
    st.markdown("**Add a raw material**")
    with st.form(key=f"add_mat_form_{sale_txn['id']}", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        new_item = c1.text_input("Item", key=f"add_mat_item_{sale_txn['id']}")
        new_qty = c2.number_input("Qty", min_value=0.0, step=0.1, key=f"add_mat_qty_{sale_txn['id']}")
        new_unit = c3.text_input("Unit", key=f"add_mat_unit_{sale_txn['id']}")
        submitted = st.form_submit_button("Add")
        if submitted:
            if not new_item.strip() or new_qty <= 0:
                st.error("Invalid entry — enter an item name and a quantity greater than zero.")
            else:
                result = ledger_engine.add_material_usage(
                    sale_txn["id"], new_item.strip(), new_qty, new_unit
                )
                if result["ok"]:
                    st.rerun()
                else:
                    st.error(_invalid_entry_message(result, new_item.strip(), new_unit))


tab1, tab2, tab3 = st.tabs(["Voice Ledger", "Inventory & Waste Management", "Financial Report"])

# ---------------- TAB 1: Voice Ledger ----------------
with tab1:
    _render_flash_messages()
    st.subheader("Record a voice note")
    st.caption('Speak naturally & clearly in any language of your choice, e.g. "5 kilo aata liya, 180 rupaye mein"')

    audio = st.audio_input("Record")

    audio_bytes, fname = None, None
    if audio is not None:
        audio_bytes, fname = audio.getvalue(), "voice_note.wav"

    if audio_bytes and st.button("Parse voice note"):
        with st.spinner("Listening..."):
            result = ledger_engine.parse_voice_note(audio_bytes, fname)

        if not result.get("ok"):
            st.error(f"Couldn't parse that: {result.get('error')}")
        else:
            st.success("Transcript: " + result.get("raw_transcript", ""))
            all_dropped = []
            all_capped = []
            for t in result.get("transactions", []):
                t["date"] = date.today().isoformat()
                if t.get("type") == "sale":
                    t = ledger_engine.calculate_margin(t)
                _, dropped, capped = ledger_engine.record_transaction_with_report(t)
                all_dropped.extend(dropped)
                all_capped.extend(capped)
            if all_dropped:
                _flash(
                    "Skipped raw material(s) not currently in stock (never purchased, "
                    "or already fully used up), so nothing was deducted or logged for: "
                    + ", ".join(sorted(set(all_dropped)))
                )
            if all_capped:
                capped_lines = [
                    f"{c['item']} (used {c['used']}, only that much was left in stock — "
                    f"the voice note said {c['requested']})"
                    for c in all_capped
                ]
                _flash("Some raw materials were reduced to match available stock: " + "; ".join(capped_lines))
            st.rerun()

    st.divider()
    st.subheader("Ledger")
    txns = database.get_transactions()
    if txns:
        header_cols = st.columns([0.4, 1.0, 0.8, 1.5, 0.7, 0.6, 0.9, 0.9, 1.1, 0.4])
        header_cols[0].checkbox(
            " ", key="select_all_txns", label_visibility="collapsed",
            on_change=_select_all_handler(txns, "id", "sel_txn_", "select_all_txns"),
        )
        for c, label in zip(header_cols[1:], ["Date", "Type", "Item", "Qty", "Unit", "Price", "Amount", "Category", ""]):
            c.markdown(f"**{label}**")

        for t in txns:
            if st.session_state.editing_txn_id == t["id"]:
                render_transaction_edit_form(t)
            else:
                render_transaction_row(t)

        render_bulk_delete_bar(txns, "id", "sel_txn_", ledger_engine.delete_transaction, "transaction(s)", "confirm_bulk_del_txn")
    else:
        st.info("No transactions yet — record your first voice note above.")

    st.divider()
    st.subheader("Raw materials used")
    st.caption(
        "Grouped by sale — expand a sale to see, edit, delete, or manually add "
        "the raw materials logged against it (handy for fixing a voice-note error)."
    )
    sale_txns = [t for t in txns if t["type"] == "sale"]
    if sale_txns:
        for t in sale_txns:
            materials = database.get_transaction_materials(t["id"])

            # Net profit/loss for this sale, priced from current inventory
            # cost against the raw materials actually logged against it
            # (same logic ledger_engine already uses for margins elsewhere —
            # just recomputed here for display, nothing is saved).
            margin_input = {
                "amount": t.get("amount", 0),
                "materials_used": [
                    {
                        "item": m["item_name"], "quantity": m["quantity"], "unit": m.get("unit", ""),
                        # historical cost basis at the time these materials were
                        # actually consumed — keeps this sale's margin stable even
                        # if current inventory cost has since changed (None for
                        # older rows recorded before cost tracking existed, in
                        # which case calculate_margin falls back to current cost)
                        "cost_per_unit": m.get("cost_per_unit"),
                    }
                    for m in materials
                ],
            }
            margin = ledger_engine.calculate_margin(margin_input)
            margin_label = f" — Net: Rs.{margin['true_margin']} ({margin['true_margin_pct']}%)"

            label = (
                f"{_display_date(t['date'])} — {_display_label(t['item'])} (Rs.{t.get('amount', 0)}) — "
                f"{len(materials)} material(s){margin_label}"
            )
            with st.expander(label):
                if materials:
                    for m in materials:
                        if st.session_state.editing_material_id == m["id"]:
                            render_material_edit_row(m, sale_date=t["date"])
                        else:
                            render_material_row(m)
                else:
                    st.caption("No raw materials logged for this sale yet.")

                st.markdown("---")
                render_add_material_form(t)
    else:
        st.info("No sales logged yet.")

# ---------------- TAB 2: Inventory & Waste Management ----------------
with tab2:
    st.subheader("Inventory")
    inventory = database.get_inventory()
    if inventory:
        header_cols = st.columns([0.4, 1.6, 0.7, 0.6, 1.1, 1.0, 1.0, 1.1, 0.4])
        header_cols[0].checkbox(
            " ", key="select_all_inv", label_visibility="collapsed",
            on_change=_select_all_handler(inventory, "id", "sel_inv_", "select_all_inv"),
        )
        for c, label in zip(
            header_cols[1:],
            ["Item", "Qty", "Unit", "Purchase Date", "Shelf Life (d)", "Cost/Unit", "Expiry Date", ""],
        ):
            c.markdown(f"**{label}**")

        for item in inventory:
            if st.session_state.editing_inv_id == item["id"]:
                render_inventory_edit_row(item)
            else:
                render_inventory_row(item)

        render_bulk_delete_bar(
            inventory, "id", "sel_inv_", database.delete_inventory_item, "inventory item(s)", "confirm_bulk_del_inv"
        )

        expiring = waste_optimizer.check_expiring_items(inventory)
        if expiring:
            st.warning(f"{len(expiring)} item(s) expiring within 3 days")

        st.subheader("Recipes for items about to expire")
        alerts = _cached_expiry_recipe_alerts(inventory)
        triggered = [a for a in alerts if a["trigger_alert"]]
        if triggered:
            for a in triggered:
                st.warning(f"**{_display_label(a['item'])}** is almost out of shelf life — try:")
                for idea in a["ideas"]:
                    st.write(f"- {idea}")
        else:
            st.caption("Nothing urgent right now.")
    else:
        st.info("No inventory logged yet.")

    st.subheader("Recipe / upcycling ideas for leftovers")
    leftovers = st.text_input("Comma-separated leftover items", "leftover flour, overripe bananas")
    if st.button("Get ideas"):
        with st.spinner("Thinking of ideas..."):
            res = waste_optimizer.generate_recipe_suggestions(
                [x.strip() for x in leftovers.split(",") if x.strip()]
            )
        if res.get("ok"):
            for idea in res["suggestions"]:
                st.write(f"- {idea}")
        else:
            st.error(res.get("error", "Something went wrong"))

# ---------------- TAB 3: Financial Report ----------------
with tab3:
    st.subheader("Financial health summary")
    business_name = st.text_input("Enterprise name", "My Tiffin Service")

    period = st.radio(
        "Period", ["This Week", "This Month", "Custom Range"],
        horizontal=True, key="report_period",
    )
    today = date.today()
    if period == "This Week":
        range_start, range_end = today - timedelta(days=today.weekday()), today
    elif period == "This Month":
        range_start, range_end = today.replace(day=1), today
    else:
        c1, c2 = st.columns(2)
        range_start = c1.date_input("Start date", today.replace(day=1), format="DD/MM/YYYY", key="report_start")
        range_end = c2.date_input("End date", today, format="DD/MM/YYYY", key="report_end")

    if range_start > range_end:
        st.error("Start date must be before end date.")
    else:
        txns = database.get_transactions(range_start.isoformat(), range_end.isoformat())
        if txns:
            metrics = credit_exporter.calculate_financial_metrics(txns)
            st.caption(f"Showing {range_start.strftime('%d/%m/%Y')} to {range_end.strftime('%d/%m/%Y')}")
            st.metric("Net Profit", f"Rs. {metrics['net_profit']}")
            report = credit_exporter.generate_summary_report(
                metrics, business_name, range_start.isoformat(), range_end.isoformat()
            )
            st.code(report)
            st.download_button("Download report (.txt)", report, file_name="neev_report.txt")
        else:
            st.info("No transactions in this period.")