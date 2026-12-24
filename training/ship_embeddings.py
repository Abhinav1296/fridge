"""Bound the trained ensemble to the vocabulary the app needs and write the shipped file.

The candidate members (``data/emb_*.json``) know ~34,700 ingredient phrases each — far too
big to deploy. This keeps:

* every ingredient token used by ``data/recipes.json`` (hand-written + imported),
* every alias target in ``data/ingredient_aliases.json``,
* an explicit **Indian kitchen** list (separate dals, hing, ajwain, jaggery, curry leaves…)
  so the model can reason about them instead of collapsing them all into "lentil",
* the ``--top`` most frequent corpus phrases (so scans of everyday items resolve),

then concatenates the L2-normalised members per token (word2vec ⊕ FastText ⊕ PPMI-SVD),
re-normalises, and writes ``data/ingredient_embeddings.json`` with app-style keys
(spaces → underscores: "toor dal" → ``toor_dal``).

Usage::

    python -m training.ship_embeddings --members emb_all_d300 emb_all_ft300 emb_ppmi_p05_cds1 \
        [--cache-dir DIR] [--top 2500]

``--cache-dir`` may point at ``<name>.npy`` + ``<name>.vocab.json`` pairs (a faster copy of
the JSON members); otherwise the JSON files in ``data/`` are read.
"""

from __future__ import annotations

import argparse
import json
import os
from typing import Any

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.join(_HERE, os.pardir, "data")

INDIAN_KITCHEN = [
    "toor dal", "moong dal", "urad dal", "chana dal", "masoor dal", "asafoetida", "hing",
    "ajwain", "jaggery", "curry leaves", "garam masala", "ghee", "besan", "methi",
    "kasuri methi", "amchur", "paneer", "turmeric", "cumin seeds", "mustard seeds",
    "fenugreek seeds", "cardamom", "cloves", "cinnamon", "bay leaf", "tamarind",
    "coconut", "coconut milk", "curd", "yogurt", "semolina", "poha", "rajma", "chickpeas",
    "green chilies", "coriander", "mint", "ginger", "garlic", "okra", "eggplant",
    "bottle gourd", "bitter gourd", "cauliflower", "spinach", "potatoes", "peas",
    "basmati rice", "chapati flour", "chaat masala", "black salt", "saffron",
    "kashmiri chili powder", "nigella seeds", "fennel seeds", "drumsticks", "mutton",
    "prawns", "cashews", "raisins", "almonds", "khoya", "condensed milk", "beetroot",
]

# App token → corpus phrase when the obvious "spaces for underscores" form is missing.
_PHRASE_FALLBACKS = {
    "black_eyed_peas": ["black-eyed peas", "black eyed peas"],
    "spring_onion": ["spring onions", "green onions", "scallions"],
    "green_chili": ["green chili", "green chilies"],
    "condensed_milk": ["sweetened condensed milk", "condensed milk"],
    "sweet_potato": ["sweet potato", "sweet potatoes"],
    "chickpea": ["chickpeas", "chickpea"],
    "egg": ["egg", "eggs"],
    "prawn": ["prawns", "shrimp"],
    "cashew": ["cashews", "cashew nuts"],
    "raisin": ["raisins"],
    "mutton": ["mutton", "lamb"],
    "pistachio": ["pistachios"],
    "walnut": ["walnuts"],
    "almond": ["almonds"],
    "peanut": ["peanuts"],
    "mushroom": ["mushrooms"],
    "beans": ["green beans", "beans"],
    "noodles": ["noodles"],
    "lentil": ["lentils"],
    "chili_powder": ["chili powder"],
    "bitter_gourd": ["bitter gourd", "bitter melon", "karela", "bitter melons"],
}


def _load(name: str, cache_dir: str | None) -> tuple[dict[str, int], np.ndarray]:
    if cache_dir and os.path.exists(os.path.join(cache_dir, name + ".npy")):
        vocab = json.load(open(os.path.join(cache_dir, name + ".vocab.json"), encoding="utf-8"))["vocab"]
        arr = np.load(os.path.join(cache_dir, name + ".npy"))
    else:
        with open(os.path.join(_DATA, name + ".json"), encoding="utf-8") as handle:
            data = json.load(handle)
        vocab = list(data["vectors"])
        arr = np.asarray([data["vectors"][t] for t in vocab], dtype=np.float32)
    arr = arr / np.maximum(np.linalg.norm(arr, axis=1, keepdims=True), 1e-9)
    return {t: i for i, t in enumerate(vocab)}, arr


def _app_needed() -> list[str]:
    with open(os.path.join(_DATA, "recipes.json"), encoding="utf-8") as handle:
        recipes = json.load(handle)["recipes"]
    with open(os.path.join(_DATA, "ingredient_aliases.json"), encoding="utf-8") as handle:
        aliases = json.load(handle).get("aliases", {})
    needed: list[str] = []
    for recipe in recipes:
        needed.extend(str(t).lower() for t in recipe.get("ingredients", []))
    needed.extend(str(v).lower() for v in aliases.values())
    return list(dict.fromkeys(needed))


def build(members: list[str], cache_dir: str | None, top: int) -> dict[str, Any]:
    loaded = [_load(m, cache_dir) for m in members]
    common = set(loaded[0][0])
    for idx, _ in loaded[1:]:
        common &= set(idx)
    order = [t for t in loaded[0][0] if t in common]  # frequency order of the first member

    def phrase_for(app_token: str) -> str | None:
        for cand in [app_token.replace("_", " "), app_token, *_PHRASE_FALLBACKS.get(app_token, [])]:
            if cand in common:
                return cand
        return None

    keep: dict[str, str] = {}  # app key -> corpus phrase
    missing: list[str] = []
    for token in _app_needed():
        phrase = phrase_for(token)
        if phrase is None:
            missing.append(token)
        else:
            keep.setdefault(token, phrase)
    for phrase in INDIAN_KITCHEN:
        if phrase in common:
            keep.setdefault(phrase.replace(" ", "_"), phrase)
    for phrase in order[:top]:
        if phrase.strip("_") and phrase.replace(" ", "").replace("-", "").isalpha():
            keep.setdefault(phrase.replace(" ", "_"), phrase)

    vectors: dict[str, list[float]] = {}
    for key, phrase in keep.items():
        parts = [arr[idx[phrase]] for idx, arr in loaded]
        vec = np.concatenate(parts)
        vec = vec / max(float(np.linalg.norm(vec)), 1e-9)
        vectors[key] = [round(float(x), 6) for x in vec]
    needed = _app_needed()
    return {
        "method": "ensemble word2vec(+)fasttext(+)ppmi-svd concat, L2-normalised per member",
        "members": members,
        "corpus": "everything (RecipeNLG + Food.com + What's Cooking ingredient lists)",
        "dim": int(sum(arr.shape[1] for _, arr in loaded)),
        "vocab_size": len(vectors),
        "app_ingredients_covered": sum(1 for t in needed if t in vectors),
        "app_ingredients_total": len(needed),
        "missing_app_tokens": missing,
        "vectors": vectors,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--members", nargs="+", required=True)
    parser.add_argument("--cache-dir")
    parser.add_argument("--top", type=int, default=2500)
    parser.add_argument("--output", default=os.path.join(_DATA, "ingredient_embeddings.json"))
    args = parser.parse_args()
    data = build(args.members, args.cache_dir, args.top)
    print(f"vocab={data['vocab_size']} dim={data['dim']} covered="
          f"{data['app_ingredients_covered']}/{data['app_ingredients_total']} missing={data['missing_app_tokens']}")
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(data, handle, separators=(",", ":"))


if __name__ == "__main__":
    main()
