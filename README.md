# Neev — AI Micro-Enterprise Copilot

An AI-powered voice ledger, inventory tracking, and financial health summary copilot for
homemakers, rural women entrepreneurs, street vendors and SHGs running small businesses.

![Architecture Diagram](neev_architecture_diagram.png)

## Live Demo

**[neevai.streamlit.app](https://neevai.streamlit.app/)**

> ⚠️ **Shared demo instance:** This hosted link runs off a single shared SQLite database with
> no per-user login yet. If someone else opens this link around the same time as you, you may
> see transactions or inventory they've logged (and vice versa). In a production version this
> would be scoped per business account with proper auth — for this prototype, it's a known
> simplification. If you'd rather see a clean, isolated run, see [Local Setup](#setup) below.

> ⚠️ **Rate limits:** Voice parsing and recipe suggestions run on Groq's free tier (~20 RPM /
> 2,000 RPD on Whisper, ~30 RPM / 1,000 RPD on GPT-OSS 120B). If several people test at once,
> you may occasionally hit a limit — the app shows an error rather than crashing, and it
> typically clears within a minute. If it persists, run locally with your own free Groq key
> (see [Local Setup](#setup) below).

**Demo Video:** https://youtu.be/U8svt7rODJ4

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
git clone https://github.com/ishaananchan/neev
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

- Raw-material name matching (voice transcript → inventory) uses fuzzy string
  matching, so very different phrasings of the same item may not resolve.
- The **app's own UI (buttons, labels, tabs) is English-only for now.** Voice
  input already works in any language, but we wanted to let people switch the
  interface itself to their own language too — we just didn't get to it this
  round, mainly time and Groq API cost constraints (translating/maintaining
  every label across languages adds real overhead for a free-tier build). On
  the roadmap.
- The hosted demo has **no per-user data isolation and no persistence across
  restarts** — see the [Live Demo](#-live-demo) section above for details. A
  production version would need auth, per-account scoping, and a persistent
  database.

## Key Features & How They Work

The design choices below are what make Neev actually usable by the people
it's built for, not just a generic ledger app.

1. **Vernacular-first, not English-first.** Voice notes are transcribed with
   Whisper and structured with GPT-OSS 120B in whatever language or mix of
   languages the person naturally speaks — Hindi, Marathi, Tulu, Tamil, and
   more, including Hinglish and code-switching mid-sentence. This is the core
   inclusivity bet: literacy and English fluency should never be the barrier
   between a business owner and formal bookkeeping.

2. **Inventory batch tracking (FEFO).** Every purchase/restock is tracked as
   its own batch (`inventory_batches`) — not merged into one row per item — so
   two purchases of the same ingredient at different prices or expiry dates
   stay distinct. Sales consume stock First-Expiring-First-Out: the batch
   closest to its expiry date is drawn down before a fresher one, spilling
   into the next batch if one alone doesn't cover the quantity sold.

3. **Historical cost-basis margins.** A sale's true cost is priced from the
   actual batch(es) its raw materials were drawn from at the time of that
   sale (quantity-weighted average if it spanned more than one batch), and
   that cost is stored permanently against the sale. So a sale's profit
   margin stays accurate and stable even months later, after later restocks
   have changed what that ingredient currently costs.

4. **Automatic near-expiry flagging + AI recipe suggestions.** Every
   inventory batch is checked against two rules before it's flagged:
   - **Staple vs. variable classification** — an AI call classifies each item
     as a "staple" (everyday basics restocked routinely and rarely wasted —
     milk, rice, flour, salt, sugar, oil) or "variable" (perishable/specialty
     items more likely to be forgotten — paneer, fresh vegetables, fruit,
     cream). Staples never trigger an alert, so the feature stays focused on
     what's actually at risk of being thrown away.
   - **The expiry-percentage rule** — for variable items, `(days_to_expiry /
     total_shelf_life) × 100` is computed; if that's **≤ 15%**, the batch is
     flagged (an already-expired batch still satisfies this, so it correctly
     stays flagged) and the AI is asked for 3 quick recipe/upcycling ideas
     for that ingredient — so a near-expiry batch turns into a suggestion,
     not silent waste.

5. **Basic financial health summary.** The ledger rolls up into a
   plain-language revenue/expense/profit report, filterable by week, month,
   or a custom range, downloadable as a text file — a first pass at giving
   an informal business owner a readable snapshot of how they're doing.

6. **Forgiving raw-material matching.** A voice transcript rarely names an
   ingredient exactly the way it was purchased ("aata" vs. "flour"). Fuzzy
   string matching resolves transcript names against actual purchase history
   before anything is deducted from stock, so small phrasing differences
   don't silently create phantom inventory items.

## Team

| Member    | Module                                          |
|-----------|-------------------------------------------------|
| [Ishaan](https://github.com/ishaananchan)    | `app.py`, `ai_connector.py`, `ledger_engine.py` |
| [Palak](https://github.com/palakharinkhede)     | `waste_optimizer.py`                            |
| [Rajnandni](https://github.com/rajnandnisamaiya) | `credit_exporter.py`                            |"Updated Team Section"
