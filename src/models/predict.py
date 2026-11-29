"""Label reviews with the trained classifier (Step 6 of docs/labeling_and_training.md).

Usage:
    python -m src.models.predict                            # all English Google reviews -> review_labels / review_topics
    python -m src.models.predict --gold-split dev           # gold dev reviews -> data/processed/predictions/deberta_dev.csv
    python -m src.models.predict --limit 200 --dry-run      # speed test, writes nothing

Applies the per-topic thresholds saved with the model and the type constraints
(generic -> no topics; staff_shoutout -> only staff_management). Writing to the database replaces
all existing rows of both tables in one transaction (one model version at a time).
"""
import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd

from src.analysis.text import load_google_reviews
from src.db.schema import connect
from src.labeling.common import MODELS_DIR, PRED_COLUMNS, PRED_DIR, gold_frame, model_input
from src.labeling.schema import REVIEW_TYPES, TOPIC_CLASSES, TOPICS
from src.models.classifier import decode, load, pick_device, predict_proba
from src.models.train_classifier import DTYPES


def run(df: pd.DataFrame, model_dir: Path, device, precision: str, batch_size: int):
    model, tok, meta, thresholds = load(model_dir, device)
    texts = [model_input(r, p, t) for r, p, t in zip(df["rating"], df["property_name"], df["text"])]
    order = np.argsort([len(t) for t in texts])  # similar lengths per batch -> less padding
    t0 = time.time()
    type_p, topic_p = predict_proba(model, tok, [texts[i] for i in order], device, meta["max_length"],
                                    batch_size, DTYPES[precision])
    inv = np.argsort(order)
    type_p, topic_p = type_p[inv], topic_p[inv]
    print(f"{len(df)} reviews in {time.time() - t0:.0f}s on {device}", flush=True)
    return type_p, topic_p, decode(type_p, topic_p, thresholds)


def write_db(df, type_p, topic_p, labels, version: str) -> None:
    label_rows = [("google_maps", rid, labels["review_type"][i], *map(float, type_p[i]), version)
                  for i, rid in enumerate(df["review_id"])]
    topic_rows = [("google_maps", rid, t, labels[t][i], *map(float, topic_p[i, j]), version)
                  for i, rid in enumerate(df["review_id"]) for j, t in enumerate(TOPICS)]
    conn = connect()
    try:
        with conn:
            conn.execute("DELETE FROM review_labels")
            conn.execute("DELETE FROM review_topics")
            conn.executemany(f"INSERT INTO review_labels (source, review_id, review_type, "
                             f"{', '.join('p_' + c for c in REVIEW_TYPES)}, model_version) VALUES (?,?,?,?,?,?,?,?)",
                             label_rows)
            conn.executemany(f"INSERT INTO review_topics (source, review_id, topic, label, "
                             f"{', '.join('p_' + c for c in TOPIC_CLASSES)}, model_version) VALUES (?,?,?,?,?,?,?,?)",
                             topic_rows)
    finally:
        conn.close()
    print(f"wrote {len(label_rows)} review_labels and {len(topic_rows)} review_topics rows (model_version={version})")


def main(args) -> None:
    device = pick_device(args.device)
    if args.gold_split:
        df = gold_frame(split=args.gold_split)
        _, _, labels = run(df, args.model_dir, device, args.precision, args.batch_size)
        pred = pd.DataFrame(labels)
        pred.insert(0, "review_id", df["review_id"].values)
        PRED_DIR.mkdir(parents=True, exist_ok=True)
        path = PRED_DIR / f"deberta_{args.gold_split}.csv"
        pred[PRED_COLUMNS].to_csv(path, index=False, encoding="utf-8-sig")
        print(f"-> {path}")
        return

    df = load_google_reviews()
    if args.limit:
        df = df.head(args.limit)
    type_p, topic_p, labels = run(df, args.model_dir, device, args.precision, args.batch_size)
    print("review_type:", pd.Series(labels["review_type"]).value_counts().to_dict())
    if args.dry_run:
        print("dry run: nothing written")
        return
    write_db(df, type_p, topic_p, labels, args.model_version or args.model_dir.name)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", type=Path, default=MODELS_DIR / "review_classifier_v1")
    ap.add_argument("--model-version", help="stored in the tables; default: the model directory name")
    ap.add_argument("--gold-split", choices=["dev", "test"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--precision", choices=DTYPES, default="bf16")
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--device", default="auto")
    main(ap.parse_args())
