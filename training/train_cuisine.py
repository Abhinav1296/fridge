"""Train the cuisine guesser and export it as plain JSON for the app.

A multinomial logistic regression over TF-IDF features of a recipe's ingredient list —
whole phrases ("garam masala") plus their words ("garam", "masala") — trained on the
What's Cooking dataset (39,774 recipes, 20 cuisines). 5-fold cross-validated accuracy is
printed (top-1 and top-3) and stored in the model file, so the app can show honest
numbers. The exported JSON holds the vocabulary, IDF weights, coefficients and
intercepts; :mod:`cuisine` scores new recipes with pure Python (no scikit-learn needed
at runtime).

Usage::

    python -m training.train_cuisine [--C 10] [--output data/cuisine_model.json]
"""

from __future__ import annotations

import argparse
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.join(_HERE, os.pardir, "data")


def features(phrases: list[str]) -> list[str]:
    """Phrase + word features. Must match :func:`cuisine._features` exactly."""
    out = ["P:" + p for p in phrases]
    for p in phrases:
        out += ["W:" + w for w in p.replace("-", " ").split()]
    return out


def main() -> None:
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold, cross_val_predict

    from training.corpora import load_whats_cooking

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--whats-cooking", default=os.path.join(_DATA, "raw", "whats_cooking_train.json"))
    parser.add_argument("--C", type=float, default=10.0)
    parser.add_argument("--output", default=os.path.join(_DATA, "cuisine_model.json"))
    args = parser.parse_args()

    recipes, labels = load_whats_cooking(args.whats_cooking)
    y = np.asarray(labels)
    vec = TfidfVectorizer(analyzer=features, min_df=2, sublinear_tf=True)
    x = vec.fit_transform(recipes)

    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=1234)
    proba = cross_val_predict(LogisticRegression(C=args.C, max_iter=3000), x, y, cv=skf,
                              method="predict_proba", n_jobs=5)
    classes = np.unique(y)
    order = np.argsort(-proba, axis=1)
    top1 = float((classes[order[:, 0]] == y).mean())
    top3 = float(np.mean([y[i] in classes[order[i, :3]] for i in range(len(y))]))
    indian = y == "indian"
    indian_recall = float((classes[order[indian, 0]] == "indian").mean())
    print(f"5-fold CV: top-1 {top1:.4f}  top-3 {top3:.4f}  indian recall {indian_recall:.4f}")

    clf = LogisticRegression(C=args.C, max_iter=3000).fit(x, y)
    vocab = {feat: int(i) for feat, i in vec.vocabulary_.items()}
    model = {
        "method": "multinomial logistic regression on phrase+word TF-IDF (sublinear tf, l2)",
        "dataset": "What's Cooking (Kaggle), 39,774 recipes, 20 cuisines",
        "cv": {"folds": 5, "top1": round(top1, 4), "top3": round(top3, 4),
               "indian_recall": round(indian_recall, 4)},
        "classes": [str(c) for c in clf.classes_],
        "vocab": vocab,
        "idf": [round(float(v), 5) for v in vec.idf_],
        "coef": [[round(float(v), 4) for v in row] for row in clf.coef_],
        "intercept": [round(float(v), 4) for v in clf.intercept_],
    }
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(model, handle, separators=(",", ":"))
    print(f"wrote {args.output}: {len(vocab)} features x {len(model['classes'])} classes")


if __name__ == "__main__":
    main()
