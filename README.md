# Neev — AI Micro-Enterprise Copilot

An AI-powered voice ledger, inventory tracking, and financial health summary copilot for
homemakers, rural women entrepreneurs, street vendors and SHGs running small businesses.

![Architecture Diagram](neev_architecture_diagram.png)

## Problem

Informal small businesses lose money to three things: unrecorded cash flows,
raw material wastage, and exclusion from formal financial records.

## What It Does

1. **Voice-First Vernacular Ledger** — record a voice note in any language; Groq's
   Whisper transcribes it and GPT-OSS 120B structures it into transactions with true margins.
2. **Inventory & Expiry Tracker** — flags items nearing expiry and generates
   AI recipe/upcycling ideas so near-expiry or leftover stock doesn't go to waste.
3. **Financial Health Summary** — turns the ledger into a plain-language
   revenue/expense/profit report, filterable by week, month, or a custom
   date range, downloadable as a text file.
4. **Per-Sale Profit Tracking** — every logged sale shows its true net
   profit/loss based on the raw materials actually consumed for it.

## Tech Stack

- **Frontend:** Streamlit
- **AI:** Groq API (free, no credit card) — Whisper Large v3 for
  speech-to-text, GPT-OSS 120B (`openai/gpt-oss-120b`) for structuring into JSON
- **Storage:** SQLite (`neev.db`, created automatically)

## Project Structure

```
neev/
├── app.py               # Streamlit UI
├── ai_connector.py       # Groq API wrapper — shared by everyone
├── ledger_engine.py       # Voice ledger & pricing
├── waste_optimizer.py     # Inventory/expiry module
├── credit_exporter.py     # Financial report module
├── database.py            # SQLite data layer — shared by everyone
├── schemas.py              # Shared data-shape reference
├── requirements.txt
├── .env.example
└── .gitignore
```

## Setup

```bash
git clone <repo-url>
cd neev
python -m venv venv

# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

pip install -r requirements.txt

cp .env.example .env    # then paste your Groq key into .env

streamlit run app.py
```

Get a free API key (no credit card) at [console.groq.com/keys](https://console.groq.com/keys).

## Known Limitations

Scope decisions made for a short build timeline:

- Inventory batches aren't tracked individually (FEFO) — a restock of an
  existing item refreshes its shelf-life/cost rather than layering a new batch.
- Raw-material name matching (voice transcript → inventory) uses fuzzy string
  matching, so very different phrasings of the same item may not resolve.
- Sale margins are priced against *current* inventory cost, not the
  historical cost at the time of that sale.

## Team

| Member    | Module                                    |
|-----------|--------------------------------------------|
| Ishaan    | `app.py`, `ai_connector.py`, `ledger_engine.py` |
| Palak     | `waste_optimizer.py`                        |
| Rajnandni | `credit_exporter.py`                        |

## Demo Video

> 🎥 Link goes here once recorded.