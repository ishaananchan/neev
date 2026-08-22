"""
waste_optimizer.py — OWNER: Palak
AI waste reduction & inventory optimizer.

CONTRACT — the only functions app.py should call:
    check_expiring_items(inventory: list[dict], within_days=3) -> list[dict]
        (filters database.get_inventory() output down to items expiring soon,
        adds a 'days_left' key to each — this one's already implemented below)
    check_expiry_recipe_alerts(inventory: list[dict]) -> list[dict]
        (the "automatic recipes for items about to expire" feature — see its
        own docstring for the exact rules and return shape)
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


def _classify_staple_or_variable(item_names: list) -> dict:
    """
    Internal — batches ALL item names into ONE AI call rather than one call
    per item, since this runs on every inventory change (see app.py's
    caching around check_expiry_recipe_alerts).

    "Staple": everyday basics that are restocked routinely and rarely go to
        waste before being used — e.g. milk, bread, sugar, salt, rice, flour.
    "Variable": specialty or perishable items more likely to be forgotten
        and go to waste — e.g. paneer, fresh vegetables, fruit, cream.

    OUTPUT: {item_name: "staple" | "variable"}. Any name the AI call fails
    on, or doesn't echo back, defaults to "variable" — that's the SAFE
    default here, since it just means the expiry-percentage rule still gets
    checked rather than an item silently never being able to alert.
    """
    if not item_names:
        return {}

    prompt = f"""
Classify each of these grocery/ingredient items as either "staple" or "variable":
- "staple": an everyday basic that's restocked routinely and rarely goes to
  waste before being used up — e.g. milk, bread, sugar, salt, rice, flour, oil
- "variable": a specialty or perishable item more likely to be forgotten and
  go to waste — e.g. paneer, fresh vegetables, fruit, cream, exotic ingredients

Items: {", ".join(item_names)}

Return ONLY JSON: {{"classifications": {{"<item name>": "staple" or "variable", ...}}}}
Use the item names exactly as given above as the keys.
"""
    result = ask_ai_json(prompt)
    if not result["ok"]:
        return {name: "variable" for name in item_names}

    classifications = result["data"].get("classifications", {})
    return {name: classifications.get(name, "variable") for name in item_names}


def check_expiry_recipe_alerts(inventory: list) -> list:
    """
    The "automatically show recipes for items about to expire" feature.

    Each item is classified internally as "staple" or "variable" (see
    _classify_staple_or_variable) — this classification is NEVER returned or
    shown in the UI, it only decides whether the expiry rule below applies:

      1. Staple items never trigger an alert.
      2. Variable items: compute (days_to_expiry / total_shelf_life) * 100.
      3. If that's <= 15%, trigger_alert = True and fetch recipe ideas for
         the item (via generate_recipe_suggestions). Otherwise, no ideas are
         fetched at all — no wasted AI call for items that aren't urgent.

    An item already past its expiry date (days_to_expiry negative) still
    satisfies "<= 15%", so it correctly still triggers.

    OUTPUT: list of dicts, one per inventory item that has both an expiry
    date and a shelf life to measure against:
        {"item": str, "trigger_alert": bool, "ideas": [str, ...]}
    "ideas" is [] whenever trigger_alert is False.
    """
    measurable = [i for i in inventory if i.get("expiry_date") and (i.get("shelf_life_days") or 0) > 0]
    if not measurable:
        return []

    classifications = _classify_staple_or_variable([i["item_name"] for i in measurable])
    today = date.today()
    results = []

    for item in measurable:
        name = item["item_name"]

        if classifications.get(name, "variable") == "staple":
            results.append({"item": name, "trigger_alert": False, "ideas": []})
            continue

        total_shelf_life = item["shelf_life_days"]
        expiry = datetime.fromisoformat(item["expiry_date"]).date()
        days_to_expiry = (expiry - today).days
        pct_remaining = (days_to_expiry / total_shelf_life) * 100

        if pct_remaining <= 15:
            recipe_result = generate_recipe_suggestions([name])
            ideas = recipe_result["suggestions"] if recipe_result["ok"] else []
            results.append({"item": name, "trigger_alert": True, "ideas": ideas})
        else:
            results.append({"item": name, "trigger_alert": False, "ideas": []})

    return results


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