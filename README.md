# Saheli — AI Micro-Enterprise Copilot

An AI-powered ledger, waste-reduction, and credit-readiness copilot for
homemakers, rural women entrepreneurs, and SHGs running small businesses.

Built for **Unstop — "AI for Public Good" (Problem Statement 5)**.

> 🖼️ Architecture diagram goes here — draw.io / Excalidraw export as PNG.

## Problem

Informal home businesses lose money to three things: unrecorded cash flows,
raw-material wastage, and exclusion from formal credit (banks / Mudra loans).

## What it does

1. **Voice-First Vernacular Ledger** — record a Hinglish voice note, Gemini
   transcribes and structures it into transactions with true margins.
2. **Waste Reduction & Inventory Optimizer** — flags items nearing expiry,
   suggests batch sizes, generates recipe/upcycling ideas for leftovers.
3. **Mudra & SHG Credit Readiness Exporter** — turns the ledger into a
   1-page financial health summary for loan applications.

## Tech stack

- **Frontend:** Streamlit
- **AI:** Groq API (free, no credit card) — Whisper Large v3 for
  speech-to-text, OpenAI GPT OSS 120B for structuring into JSON
- **Storage:** SQLite (`saheli.db`, created automatically)

## Project structure

```
saheli/
├── app.py               # Streamlit UI (Ishaan)
├── ai_connector.py       # Groq API wrapper — shared by everyone
├── ledger_engine.py       # Voice ledger & pricing (Ishaan)
├── waste_optimizer.py     # Waste/inventory module (Palak)
├── credit_exporter.py     # Credit-readiness module (Rajnandni)
├── database.py            # SQLite data layer — shared by everyone
├── schemas.py              # Shared data-shape reference
├── requirements.txt
├── .env.example
└── .gitignore
```

## Setup

```bash
git clone <repo-url>
cd saheli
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

## Deployment

Push this repo to GitHub, then deploy for free on
[Streamlit Community Cloud](https://share.streamlit.io):
point it at `app.py`, and add `GROQ_API_KEY` under **App settings → Secrets**
in the same `KEY=value` format as `.env`.

## Team

| Member    | Module                                    |
|-----------|--------------------------------------------|
| Ishaan    | `app.py`, `ai_connector.py`, `ledger_engine.py` |
| Palak     | `waste_optimizer.py`                        |
| Rajnandni | `credit_exporter.py`                        |

## Demo video

> 🎥 Link goes here once recorded.
