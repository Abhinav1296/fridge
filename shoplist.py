"""Group a shopping list by aisle and format it as plain text for sharing (WhatsApp / copy).

Pure functions; the category comes from the item's canonical ingredient token (via the
recommender's normalizer, injected by the caller), so "Tomatoes", "tamatar" and "tomato"
all land under Vegetables.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

CATEGORY_ORDER = [
    "Vegetables", "Fruits", "Dairy & eggs", "Meat & fish", "Grains, dals & flours",
    "Spices & pantry", "Other",
]
_EMOJI = {
    "Vegetables": "🥬", "Fruits": "🍎", "Dairy & eggs": "🥛", "Meat & fish": "🍗",
    "Grains, dals & flours": "🌾", "Spices & pantry": "🧂", "Other": "🛒",
}

_CATEGORY_TOKENS: dict[str, set[str]] = {
    "Vegetables": {
        "onion", "tomato", "potato", "garlic", "ginger", "green_chili", "capsicum", "carrot",
        "spinach", "cauliflower", "cabbage", "peas", "beans", "okra", "eggplant", "cucumber",
        "coriander", "mint", "methi", "mushroom", "bottle_gourd", "bitter_gourd", "pumpkin",
        "radish", "beetroot", "sweet_potato", "spring_onion", "corn", "broccoli", "lettuce",
        "zucchini", "celery", "drumstick", "curry_leaves", "basil", "lemon",
    },
    "Fruits": {
        "banana", "apple", "mango", "orange", "grapes", "papaya", "pineapple", "pomegranate",
        "watermelon", "strawberry", "pear", "guava", "avocado", "coconut", "lime", "raisin",
        "dates", "kiwi", "berries", "blueberries",
    },
    "Dairy & eggs": {
        "milk", "curd", "yogurt", "paneer", "butter", "cheese", "cream", "ghee", "egg",
        "khoya", "condensed_milk", "buttermilk", "coconut_milk",
    },
    "Meat & fish": {"chicken", "mutton", "fish", "prawn", "egg_white", "lamb"},
    "Grains, dals & flours": {
        "rice", "basmati_rice", "flour", "atta", "besan", "semolina", "poha", "oats", "bread",
        "pasta", "noodles", "lentil", "toor_dal", "moong_dal", "masoor_dal", "urad_dal",
        "chana_dal", "chickpea", "rajma", "kidney_beans", "black_eyed_peas", "quinoa",
        "vermicelli", "tortilla",
    },
    "Spices & pantry": {
        "salt", "sugar", "oil", "jaggery", "turmeric", "cumin", "garam_masala", "chili_powder",
        "coriander_powder", "mustard_seeds", "hing", "asafoetida", "ajwain", "cardamom",
        "cloves", "cinnamon", "bay_leaf", "tamarind", "vinegar", "soy_sauce", "honey",
        "peanut", "cashew", "almond", "walnut", "pistachio", "tea", "coffee", "ketchup",
    },
}
_TOKEN_TO_CATEGORY = {tok: cat for cat, toks in _CATEGORY_TOKENS.items() for tok in toks}


def categorize(name: str, normalize: Callable[[str], str] | None = None) -> str:
    """Aisle for one item name (falls back to "Other")."""
    text = " ".join(str(name).lower().split())
    candidates = [text, text.replace(" ", "_")]
    if normalize is not None:
        try:
            candidates.insert(0, normalize(text))
        except Exception:  # noqa: BLE001 — grouping is cosmetic; never fail on it
            pass
    for token in candidates:
        if token in _TOKEN_TO_CATEGORY:
            return _TOKEN_TO_CATEGORY[token]
    last = text.split(" ")[-1] if text else ""
    return _TOKEN_TO_CATEGORY.get(last, "Other")


def group(
    items: Iterable[Mapping[str, Any]], normalize: Callable[[str], str] | None = None
) -> list[dict[str, Any]]:
    """Open (not bought) items grouped by aisle, in store order."""
    buckets: dict[str, list[str]] = {}
    for item in items:
        if item.get("done"):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        qty = str(item.get("qty") or "").strip()
        label = f"{name} ({qty})" if qty else name
        buckets.setdefault(categorize(name, normalize), []).append(label)
    return [
        {"category": cat, "emoji": _EMOJI[cat], "items": sorted(buckets[cat], key=str.lower)}
        for cat in CATEGORY_ORDER if cat in buckets
    ]


def as_text(groups: list[dict[str, Any]], title: str = "Shopping list") -> str:
    """WhatsApp-friendly text: bold title, one aisle per block, bullet per item."""
    if not groups:
        return f"*{title}*\n(nothing to buy)"
    lines = [f"*{title}*"]
    for g in groups:
        lines.append("")
        lines.append(f"{g['emoji']} *{g['category']}*")
        lines.extend(f"• {name}" for name in g["items"])
    lines.append("")
    lines.append("— sent from Frost")
    return "\n".join(lines)
