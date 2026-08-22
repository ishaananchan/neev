"""
waste_optimizer.py — OWNER: Palak
AI waste reduction & inventory optimizer.

CONTRACT — the only functions app.py should call:
    check_expiring_items(inventory: list[dict], within_days=3) -> list[dict]
        (filters database.get_inventory() output down to items expiring soon,
        adds a 'days_left' key to each — this one's already implemented below)
    suggest_batch_size(item_name: str, past_sales: list[dict]) -> dict
        {"item": str, "suggested_qty": number, "reasoning": str}   <- TODO, build this
    generate_recipe_suggestions(leftover_items: list[str]) -> dict
        {"ok": bool, "suggestions": [str, ...]}  (already implemented below,
        uses ai_connector.ask_gemini_json as an example of how to call Gemini
        for text-only prompts)

Palak: build out suggest_batch_size(). Test standalone with
    python waste_optimizer.py
before wiring anything into app.py — the __main__ block below is your sandbox.
"""

from datetime import datetime, date

from ai_connector import ask_ai_json


def check_expiring_items(inventory: list, within_days: int = 3) -> list:
    today = date.today()
    expiring = []
    for item in inventory:
        expiry = datetime.fromisoformat(item["expiry_date"]).date()
        days_left = (expiry - today).days
        if days_left <= within_days:
            item = dict(item)
            item["days_left"] = days_left
            expiring.append(item)
    return expiring


def suggest_batch_size(item_name: str, past_sales: list) -> dict:
    # TODO (Palak): replace this placeholder with real logic — e.g. average
    # of the last N days' sold quantity for item_name, pulled from
    # database.get_transactions() filtered to type == "sale".
    return {"item": item_name, "suggested_qty": 0, "reasoning": "TODO: not implemented yet"}


def generate_recipe_suggestions(leftover_items: list) -> dict:
    prompt = f"""
Suggest 3 creative Indian recipes or upcycling ideas using these leftover
home-business ingredients: {", ".join(leftover_items)}.
Keep each idea to one short sentence.
Return ONLY JSON: {{"suggestions": ["idea 1", "idea 2", "idea 3"]}}
"""
    result = ask_ai_json(prompt)
    if result["ok"]:
        return {"ok": True, "suggestions": result["data"].get("suggestions", [])}
    return {"ok": False, "suggestions": [], "error": result.get("error")}


if __name__ == "__main__":
    # quick manual test — run: python waste_optimizer.py
    print(generate_recipe_suggestions(["leftover flour", "overripe bananas"]))
