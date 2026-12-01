"""Build the training data and the Colab upload package for the review classifier.

    python -m src.models.prepare_training_data

Reads data/processed/labels/train_pool_v1.csv (reviews, train/val split by property) and llm_train_v1.jsonl
(Claude Haiku labels, schema v1.2) and writes:
    training/data/train_v2.jsonl   one review per line, text cleaned with clean_text (same as inference)
    training/colab_package.zip     train_classifier.py + data/train_v2.jsonl, to upload to Google Drive
"""
import json
import zipfile
from pathlib import Path

import pandas as pd

from src import config
from src.analysis.text import clean_text

ROOT = config.DB_PATH.parents[2]
LABELS = config.DB_PATH.parent / "labels"
TRAINING = ROOT / "training"
TOPICS = ["maintenance_repairs", "unit_facilities", "elevators_access", "pests_mold", "noise", "cleanliness",
          "safety_security", "parking", "staff_management", "leasing_process", "fees_deposit", "amenities",
          "unit_building", "location"]


def main() -> None:
    pool = pd.read_csv(LABELS / "train_pool_v1.csv")
    labels = {}
    for line in open(LABELS / "llm_train_v1.jsonl", encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            labels[r["review_id"]] = r
    missing = set(pool.review_id) - set(labels)
    assert not missing, f"{len(missing)} pool reviews have no label"
    shared = set(pool[pool.split == "train"].place_id) & set(pool[pool.split == "val"].place_id)
    assert not shared, f"{len(shared)} properties in both train and val"

    out = TRAINING / "data" / "train_v2.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for r in pool.itertuples():
            lab = labels[r.review_id]
            topics = {t: lab["topics"].get(t) or "none" for t in TOPICS}
            f.write(json.dumps({"review_id": r.review_id, "place_id": r.place_id, "split": r.split,
                                "rating": int(r.rating), "property_name": r.property_name,
                                "text": clean_text(r.text), "review_type": lab["review_type"],
                                "topics": topics}, ensure_ascii=False) + "\n")
    package = TRAINING / "colab_package.zip"
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(TRAINING / "train_classifier.py", "train_classifier.py")
        z.write(out, "data/train_v2.jsonl")
    print(pool.split.value_counts().to_string())
    print(f"{len(pool)} reviews -> {out}\npackage -> {package} ({package.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
