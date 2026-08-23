"""
ai_connector.py — Neev's shared AI API wrapper.

This is the ONLY file that should call the AI provider directly.
Every other module (ledger_engine, waste_optimizer, credit_exporter)
calls the functions below instead of writing their own API calls.
Keeping this centralized means:
  - one place to fix bugs / rate-limit errors
  - one place to swap models/providers later
  - teammates don't need to learn the SDK, just these function signatures

Provider: Groq (https://console.groq.com) — free tier, no credit card required.
  - Whisper Large v3 Turbo for speech-to-text (voice note -> transcript)
  - GPT-OSS 120B (openai/gpt-oss-120b) for turning that transcript into structured JSON
  - Free limits: ~20 RPM / 2,000 requests/day on Whisper,
    ~30 RPM / 1,000 requests/day on GPT-OSS — plenty for a hackathon demo.
Get a key at: https://console.groq.com/keys
Docs: https://console.groq.com/docs
"""

import os
import json

from groq import Groq
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.environ.get("GROQ_API_KEY")
STT_MODEL = "whisper-large-v3"
LLM_MODEL = "openai/gpt-oss-120b"

if not API_KEY:
    raise RuntimeError(
        "GROQ_API_KEY not found. Copy .env.example to .env and paste in "
        "your Groq key (https://console.groq.com/keys) — free, no card needed."
    )

client = Groq(api_key=API_KEY)


def transcribe_and_parse_voice_note(audio_bytes: bytes, filename: str = "voice_note.wav") -> dict:
    """
    INPUT:
        audio_bytes — raw bytes from st.audio_input() or a file upload
        filename    — any filename with the right extension (.wav/.mp3/.m4a/...),
                      Groq uses the extension to figure out the format

    OUTPUT (always a dict — check "ok" before using anything else):
        success: {
          "ok": True,
          "raw_transcript": "Bought 5kg flour for 180 rupees...",
          "transactions": [
             {"type": "purchase", "item": "flour", "quantity": 5, "unit": "kg",
              "unit_price": 36.0, "amount": 180.0, "category": "raw_material"},
             ...
          ]
        }
        failure: {"ok": False, "error": "..."}
    """
    try:
        # Step 1 — speech to text (Whisper, free on Groq)
        transcription = client.audio.transcriptions.create(
            file=(filename, audio_bytes),
            model=STT_MODEL,
            response_format="json",
        )
        raw_text = transcription.text

        # Step 2 — structure the transcript into JSON (GPT-OSS 120B, free on Groq)
        extraction_prompt = f"""
You are a bookkeeping assistant for an Indian home-business owner. The transcript
below may be in Hinglish or a regional Indian language mixed with English. Extract
EVERY purchase or sale mentioned. A "sale" line may also mention raw materials
that were used to make what was sold (e.g. "sold 10 tiffins for 800, used 2kg
rice and half litre oil") — capture those as materials_used.

Transcript: \"\"\"{raw_text}\"\"\"

Return ONLY valid JSON (no markdown fences, no commentary) in this exact shape:
{{
  "transactions": [
    {{
      "type": "purchase" or "sale",
      "item": "<item name, translated to English>",
      "quantity": <number>,
      "unit": "<kg / pcs / litre / etc>",
      "unit_price": <number, price per single unit in INR>,
      "amount": <number, total INR amount for this line>,
      "category": "raw_material" or "finished_good" or "labor" or "utility" or "other",
      "shelf_life_days": <integer, ONLY for a "purchase" of raw_material/finished_good —
          your best estimate of typical shelf life in days for this item
          (e.g. flour=180, milk=2, cooked food=1, onions=30). Omit for sales.>,
      "materials_used": [
          {{"item": "<name>", "quantity": <number>, "unit": "<kg/pcs/litre/etc>"}}
      ]
      <- ONLY for "sale" lines: raw materials consumed to make what was sold.
      Empty list if the transcript doesn't mention any. Omit this key entirely
      for "purchase" lines.
    }}
  ]
}}
If an amount is stated but quantity/unit_price isn't, infer unit_price as
amount / quantity when quantity is known, otherwise set unit_price to 0.
"""
        completion = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[{"role": "user", "content": extraction_prompt}],
            response_format={"type": "json_object"},
        )
        parsed = json.loads(completion.choices[0].message.content)
        parsed["raw_transcript"] = raw_text
        parsed["ok"] = True
        return parsed
    except Exception as e:
        return {"ok": False, "error": str(e)}


def ask_ai_json(prompt: str) -> dict:
    """
    Generic text-in, JSON-out helper for waste_optimizer.py and credit_exporter.py.

    INPUT:  a prompt string that itself specifies the exact JSON shape you want back
            (see waste_optimizer.generate_recipe_suggestions for an example)
    OUTPUT: {"ok": True, "data": {...}} or {"ok": False, "error": "..."}
    """
    try:
        completion = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        return {"ok": True, "data": json.loads(completion.choices[0].message.content)}
    except Exception as e:
        return {"ok": False, "error": str(e)}