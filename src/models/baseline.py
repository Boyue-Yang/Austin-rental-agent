"""TF-IDF + logistic regression baseline, one classifier per head, trained on the same LLM labels as DeBERTa.

Usage:
    python -m src.models.baseline                          # train on llm_train_v1.jsonl, report val metrics
    python -m src.models.baseline --fake 400               # pipeline test with random labels
    python -m src.models.baseline --predict-gold dev       # write data/processed/predictions/baseline_dev.csv

Output: models/baseline_v1/model.joblib (+ metrics.json).
"""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from src.labeling.common import LABELS_DIR, MODELS_DIR, PRED_COLUMNS, PRED_DIR, gold_frame, load_jsonl, model_input
from src.labeling.schema import TOPIC_CLASSES, TOPICS
from src.models.classifier import apply_constraints
from src.models.metrics import score


def inputs(df: pd.DataFrame) -> list[str]:
    return [model_input(r, p, t) for r, p, t in zip(df["rating"], df["property_name"], df["text"])]


def fit(train: pd.DataFrame, C: float) -> dict:
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=200_000, sublinear_tf=True)
    X = vec.fit_transform(inputs(train))
    heads = {}
    for col in ["review_type", *TOPICS]:
        y = train[col].to_numpy()
        if len(set(y)) < 2:  # constant column: nothing to learn
            heads[col] = y[0]
            continue
        heads[col] = LogisticRegression(C=C, max_iter=2000, class_weight="balanced").fit(X, y)
    return {"vectorizer": vec, "heads": heads}


def predict(model: dict, df: pd.DataFrame) -> pd.DataFrame:
    X = model["vectorizer"].transform(inputs(df))
    out, topic_p = {}, np.zeros((len(df), len(TOPICS), len(TOPIC_CLASSES)))
    for col, clf in model["heads"].items():
        if isinstance(clf, str):
            out[col] = np.full(len(df), clf, dtype=object)
            if col in TOPICS:
                topic_p[:, TOPICS.index(col), TOPIC_CLASSES.index(clf)] = 1
            continue
        out[col] = clf.predict(X).astype(object)
        if col in TOPICS:
            p = clf.predict_proba(X)
            for k, c in enumerate(clf.classes_):
                topic_p[:, TOPICS.index(col), TOPIC_CLASSES.index(c)] = p[:, k]
    apply_constraints(out, topic_p)
    return pd.DataFrame(out)


def main(args) -> None:
    out_dir = args.out
    if args.predict_gold:
        model = joblib.load(out_dir / "model.joblib")
        gold = gold_frame(split=args.predict_gold)
        pred = predict(model, gold)
        pred.insert(0, "review_id", gold["review_id"])
        PRED_DIR.mkdir(parents=True, exist_ok=True)
        path = PRED_DIR / f"baseline_{args.predict_gold}.csv"
        pred[PRED_COLUMNS].to_csv(path, index=False, encoding="utf-8-sig")
        print(f"{len(pred)} predictions -> {path}")
        return

    if args.fake:
        from src.models.train_classifier import fake_data
        df = fake_data(args.fake, args.seed)
    else:
        df = load_jsonl(args.data)
    train, val = df[df["split"] == "train"].reset_index(drop=True), df[df["split"] == "val"].reset_index(drop=True)
    model = fit(train, args.C)
    res = score(val, predict(model, val))
    print(f"{len(train)} train / {len(val)} val{' (FAKE random labels)' if args.fake else ''}: "
          f"val type accuracy {res['type_acc']:.3f}, mean topic macro F1 {res['mean_topic_macro_f1']:.3f}")
    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, out_dir / "model.joblib")
    (out_dir / "metrics.json").write_text(json.dumps({"train_data": "FAKE" if args.fake else str(args.data),
                                                      "C": args.C, "val": res}, indent=2))
    print(f"-> {out_dir}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=LABELS_DIR / "llm_train_v1.jsonl")
    ap.add_argument("--fake", type=int, default=0)
    ap.add_argument("--out", type=Path, default=MODELS_DIR / "baseline_v1")
    ap.add_argument("--C", type=float, default=4.0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--predict-gold", choices=["dev", "test"])
    main(ap.parse_args())
