"""Evaluate review classifiers on the human test set and the GPT audit, with and without chunking.

    python -m src.models.evaluate_classifier models/review_classifier_v1 models/review_classifier_v2
    python -m src.models.evaluate_classifier models/review_classifier_v2 --check   # also verify vs Colab output

Evaluation sets:
    gold_test   400 human-reviewed test reviews (data/processed/gold/test_G0101-G0500_final.csv). All of their
                properties also appear in the training pool, so this measures new reviews of known properties.
    audit_val   GPT-labeled audit reviews (labels/audit_v1) from the validation split: no model trained on them.
                The audit rows from the train split are training data for every model and are not used here.
Metrics: type accuracy, topic macro F1 over pos/neg (the handover's metric), 95% bootstrap CI over reviews,
and the same on reviews longer than 256 tokens. --check compares local probabilities on the validation split
with val_probabilities.npz written by training/train_classifier.py (inference must match training).
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src import config
from src.models.review_classifier import ReviewClassifier

GOLD = config.DB_PATH.parent / "gold"
AUDIT = config.DB_PATH.parent / "labels" / "audit_v1"
ROOT = config.DB_PATH.parents[2]


def load_sets(topics: list[str]) -> dict[str, pd.DataFrame]:
    meta = pd.read_csv(GOLD / "gold_v1.csv", encoding="utf-8-sig")[["sample_id", "rating", "property_name", "text"]]
    gold = pd.read_csv(GOLD / "test_G0101-G0500_final.csv", encoding="utf-8-sig").drop(columns=["text"])
    gold = meta.merge(gold, on="sample_id")
    key = pd.read_csv(AUDIT / "audit_key.csv", encoding="utf-8-sig")[["sample_id", "split"]]
    audit = pd.read_csv(AUDIT / "audit_output.csv", encoding="utf-8-sig").merge(key, on="sample_id").merge(
        pd.read_csv(AUDIT / "audit_input.csv", encoding="utf-8-sig"), on="sample_id")
    audit = audit[audit.split == "val"]
    sets = {"gold_test": gold, "audit_val": audit}
    for d in sets.values():
        d[topics] = d[topics].fillna("none").replace("", "none")
    return sets


def topic_f1(ref: np.ndarray, pred: np.ndarray) -> float:
    vals = []
    for j in range(ref.shape[1]):
        for c in ("pos", "neg"):
            denom = (ref[:, j] == c).sum() + (pred[:, j] == c).sum()
            if denom:
                vals.append(2 * ((ref[:, j] == c) & (pred[:, j] == c)).sum() / denom)
    return float(np.mean(vals))


def score(d, types, labels, topics, mask=None, n_boot=1000):
    mask = np.ones(len(d), bool) if mask is None else mask
    ref_t, ref = d.review_type.values[mask], d[topics].values[mask]
    pt, pl = np.array(types)[mask], np.array(labels)[mask]
    rng = np.random.default_rng(0)
    boots = [topic_f1(ref[b], pl[b]) for b in (rng.integers(0, len(ref), len(ref)) for _ in range(n_boot))]
    return {"n": int(mask.sum()), "type_acc": float((pt == ref_t).mean()), "topic_f1": topic_f1(ref, pl),
            "f1_ci": (float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5)))}


def check(clf: ReviewClassifier, model_dir: Path) -> None:
    npz = model_dir / "val_probabilities.npz"
    if not npz.exists():
        print(f"  check: {npz.name} not found (v1 has none)")
        return
    saved = np.load(npz)
    rows = {r["review_id"]: r for r in map(json.loads, open(ROOT / "training" / "data" / "train_v2.jsonl",
                                                             encoding="utf-8")) if r["split"] == "val"}
    ids = list(saved["review_id"])
    inputs = [clf.cfg["input_format"].format(rating=rows[i]["rating"], property_name=rows[i]["property_name"] or "",
                                             text=rows[i]["text"]) for i in ids]
    type_p, topic_p = clf.probabilities(inputs)
    print(f"  check vs Colab ({len(ids)} val reviews): max |diff| type {np.abs(type_p - saved['type_p']).max():.4f}, "
          f"topic {np.abs(topic_p - saved['topic_p']).max():.4f}; type argmax agreement "
          f"{(type_p.argmax(1) == saved['type_p'].argmax(1)).mean():.4f} (fp16 here: small diffs are expected)")


def main(model_dirs: list[Path], do_check: bool) -> None:
    results = []
    for md in model_dirs:
        clf = ReviewClassifier(md)
        print(f"{clf.version} (max_length {clf.max_length})", flush=True)
        if do_check:
            check(clf, md)
        sets = load_sets(clf.topics)
        for name, d in sets.items():
            rows = list(zip(d.rating, d.property_name, d.text))
            long_mask = np.array([len(clf.tok(clf.format(*r))["input_ids"]) > 256 for r in rows])
            for chunk in (False, True):
                types, labels, _, _ = clf.predict(rows, 32, chunk)
                for subset, mask in (("all", None), (">256 tok", long_mask)):
                    s = score(d, types, labels, clf.topics, mask)
                    results.append({"model": clf.version, "set": name, "subset": subset,
                                    "chunking": "on" if chunk else "off", "n": s["n"],
                                    "type_acc": round(s["type_acc"], 3), "topic_f1": round(s["topic_f1"], 3),
                                    "f1_95ci": f"[{s['f1_ci'][0]:.3f}, {s['f1_ci'][1]:.3f}]"})
        del clf
    out = pd.DataFrame(results)
    print(out.to_string(index=False))
    path = ROOT / "data" / "processed" / "labels" / "classifier_eval.csv"
    out.to_csv(path, index=False)
    print(f"-> {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model_dirs", nargs="+", type=Path)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    main(a.model_dirs, a.check)
