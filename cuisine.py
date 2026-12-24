"""Cuisine guesser: which of 20 cuisines does a list of ingredients look like?

Scores ingredient lists with the logistic-regression model trained by
``training/train_cuisine.py`` (phrase + word TF-IDF features, What's Cooking dataset),
using only the standard library — the model ships as ``data/cuisine_model.json``. If the
file is missing the guesser simply reports itself unavailable; nothing else depends on it.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

logger = logging.getLogger(__name__)

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "cuisine_model.json")
_WS = re.compile(r"\s+")
_LEADING_JUNK = re.compile(r"^(fresh|dried|ground|chopped|minced|large|small|whole)\s+")

LABELS = {
    "southern_us": "Southern US", "cajun_creole": "Cajun / Creole", "indian": "Indian",
    "italian": "Italian", "mexican": "Mexican", "chinese": "Chinese", "french": "French",
    "thai": "Thai", "japanese": "Japanese", "greek": "Greek", "spanish": "Spanish",
    "korean": "Korean", "vietnamese": "Vietnamese", "moroccan": "Moroccan",
    "british": "British", "filipino": "Filipino", "irish": "Irish", "jamaican": "Jamaican",
    "russian": "Russian", "brazilian": "Brazilian",
}

_model: dict[str, Any] | None = None
_loaded = False


def reset_cache() -> None:
    global _model, _loaded
    _model, _loaded = None, False


def _load() -> dict[str, Any] | None:
    global _model, _loaded
    if not _loaded:
        _loaded = True
        try:
            with open(os.environ.get("CUISINE_MODEL_PATH", _PATH), encoding="utf-8") as handle:
                _model = json.load(handle)
        except (OSError, ValueError):
            logger.info("Cuisine model unavailable; cuisine guesses disabled")
            _model = None
    return _model


def available() -> bool:
    return _load() is not None


def stats() -> dict[str, Any] | None:
    """Cross-validated accuracy stored with the model (for the About page)."""
    model = _load()
    if model is None:
        return None
    return {"method": model.get("method"), "dataset": model.get("dataset"), **model.get("cv", {})}


def _normalize(phrase: str) -> str:
    text = _WS.sub(" ", str(phrase).strip().lower()).replace("_", " ")
    return _LEADING_JUNK.sub("", text).strip()


def _features(phrases: list[str]) -> list[str]:
    out = ["P:" + p for p in phrases]
    for p in phrases:
        out += ["W:" + w for w in p.replace("-", " ").split()]
    return out


def predict(ingredients: Iterable[str], top: int = 3) -> list[dict[str, Any]]:
    """Return the ``top`` most likely cuisines as ``[{cuisine, label, probability}]``.

    Empty if the model is unavailable or none of the ingredients are known to it.
    """
    model = _load()
    if model is None:
        return []
    phrases = list(dict.fromkeys(p for p in (_normalize(x) for x in ingredients) if p))
    vocab: Mapping[str, int] = model["vocab"]
    counts = Counter(f for f in _features(phrases) if f in vocab)
    if not counts:
        return []
    idf = model["idf"]
    weights = {vocab[f]: (1.0 + math.log(c)) * idf[vocab[f]] for f, c in counts.items()}
    norm = math.sqrt(sum(w * w for w in weights.values())) or 1.0
    scores = []
    for row, bias in zip(model["coef"], model["intercept"]):
        scores.append(bias + sum(row[i] * w / norm for i, w in weights.items()))
    peak = max(scores)
    exps = [math.exp(s - peak) for s in scores]
    total = sum(exps)
    ranked = sorted(zip(model["classes"], (e / total for e in exps)), key=lambda kv: -kv[1])
    return [
        {"cuisine": c, "label": LABELS.get(c, c.replace("_", " ").title()), "probability": round(p, 3)}
        for c, p in ranked[: max(1, int(top))]
    ]


def confidence_label(probability: float) -> str:
    if probability >= 0.7:
        return "high"
    if probability >= 0.4:
        return "medium"
    return "low"


def for_recipe(recipe: Mapping[str, Any]) -> dict[str, Any] | None:
    """Best guess for one recipe, from its full ingredient lines when it has them."""
    lines = list(recipe.get("ingredient_lines") or [])
    if not lines:
        lines = [str(t) for t in recipe.get("ingredients", [])] + [str(t) for t in recipe.get("pantry", [])]
    guesses = predict(lines, top=3)
    if not guesses:
        return None
    best = guesses[0]
    return {**best, "confidence": confidence_label(best["probability"]), "alternatives": guesses[1:]}
