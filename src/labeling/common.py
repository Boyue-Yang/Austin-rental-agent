"""Shared pieces of the labeling / training pipeline: paths, model input text, label file formats.

Every system (LLM, baseline, DeBERTa) writes predictions for a set of reviews in the same CSV format as
gold_v1_labels.csv: review_id, review_type, one column per topic with none / pos / neg.
"""
import json
from pathlib import Path

import pandas as pd

from src import config
from src.labeling.schema import TOPICS

PROCESSED = config.DB_PATH.parent
GOLD_DIR = PROCESSED / "gold"
LABELS_DIR = PROCESSED / "labels"
LLM_RAW_DIR = config.ROOT / "data" / "raw" / "llm_labels"
MODELS_DIR = config.ROOT / "models"
PRED_DIR = PROCESSED / "predictions"

PRED_COLUMNS = ["review_id", "review_type", *TOPICS]


def model_input(rating, property_name, text) -> str:
    """The one input string used by DeBERTa and the baseline, at training and prediction time."""
    return f"{int(rating)} stars | {property_name or ''} | {text}"


def load_jsonl(path: Path) -> pd.DataFrame:
    """Labeled jsonl (review_id, place_id, split, rating, property_name, text, review_type, topics{})
    -> flat frame with one column per topic (none / pos / neg)."""
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").split("\n") if line.strip()]  # not splitlines(): review text can hold \u2028 etc.
    df = pd.DataFrame(rows)
    for t in TOPICS:
        df[t] = df["topics"].map(lambda d: d.get(t) or "none")
    return df.drop(columns=["topics"])


def gold_frame(gold: str = "gold_v1", split: str = "dev") -> pd.DataFrame:
    """Gold reviews of one split with their model input fields (no labels)."""
    meta = pd.read_csv(GOLD_DIR / f"{gold}.csv", encoding="utf-8-sig", dtype={"review_id": str})
    return meta[meta["split"] == split].reset_index(drop=True)
