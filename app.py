"""
app.py — Saheli main Streamlit UI. OWNER: Ishaan (integration)
Run with: streamlit run app.py

This file should stay thin — it wires the UI to the four modules below.
Actual logic lives in ledger_engine.py / waste_optimizer.py / credit_exporter.py
so all three of you can edit your own file without touching this one.
"""

from datetime import date

import pandas as pd
import streamlit as st

import credit_exporter
import database
import ledger_engine
import waste_optimizer

database.init_db()

st.set_page_config(page_title="Saheli", page_icon="🪔", layout="wide")
st.title("🪔 Saheli — Your Micro-Enterprise Copilot")

tab1, tab2, tab3 = st.tabs(["🎙️ Voice Ledger", "📦 Waste & Inventory", "📊 Credit Report"])

# ---------------- TAB 1: Voice Ledger ----------------
with tab1:
    st.subheader("Record a voice note")
    st.caption('Speak naturally — Hinglish is fine, e.g. "5 kilo aata liya, 180 rupaye mein"')

    audio = st.audio_input("Record")
    uploaded = st.file_uploader("...or upload a voice note", type=["wav", "mp3", "m4a"])

    audio_bytes, fname = None, None
    if audio is not None:
        audio_bytes, fname = audio.getvalue(), "voice_note.wav"
    elif uploaded is not None:
        audio_bytes, fname = uploaded.getvalue(), uploaded.name

    if audio_bytes and st.button("Parse voice note"):
        with st.spinner("Listening..."):
            result = ledger_engine.parse_voice_note(audio_bytes, fname)

        if not result.get("ok"):
            st.error(f"Couldn't parse that: {result.get('error')}")
        else:
            st.success("Transcript: " + result.get("raw_transcript", ""))
            for t in result.get("transactions", []):
                t["date"] = date.today().isoformat()
                if t.get("type") == "sale":
                    t = ledger_engine.calculate_margin(t)
                database.add_transaction(
                    t["date"], t["type"], t["item"], t.get("quantity"),
                    t.get("unit"), t.get("unit_price"), t["amount"], t.get("category"),
                )
            st.rerun()

    st.divider()
    st.subheader("Ledger")
    txns = database.get_transactions()
    if txns:
        st.dataframe(pd.DataFrame(txns), use_container_width=True)
    else:
        st.info("No transactions yet — record your first voice note above.")

# ---------------- TAB 2: Waste & Inventory ----------------
with tab2:
    st.subheader("Inventory")
    inventory = database.get_inventory()
    if inventory:
        st.dataframe(pd.DataFrame(inventory), use_container_width=True)
        expiring = waste_optimizer.check_expiring_items(inventory)
        if expiring:
            st.warning(f"{len(expiring)} item(s) expiring within 3 days")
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

# ---------------- TAB 3: Credit Report ----------------
with tab3:
    st.subheader("Financial health summary")
    business_name = st.text_input("Business / SHG name", "My Tiffin Service")
    txns = database.get_transactions()
    if txns:
        metrics = credit_exporter.calculate_financial_metrics(txns)
        st.metric("Net Profit", f"Rs. {metrics['net_profit']}")
        report = credit_exporter.generate_summary_report(metrics, business_name)
        st.code(report)
        st.download_button("Download report (.txt)", report, file_name="saheli_report.txt")
    else:
        st.info("Log some transactions first — head to the Voice Ledger tab.")
