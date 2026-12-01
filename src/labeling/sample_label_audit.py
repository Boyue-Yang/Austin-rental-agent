"""Sample training reviews (with their Haiku labels) for an independent audit by another LLM or a person.

    python -m src.labeling.sample_label_audit --pool <train_pool_v1.csv> --labels <llm_train_v1.jsonl>

Output in data/processed/labels/audit_v1/:
    audit_input.csv     blind: sample_id, rating, property_name, text (no labels or group, to avoid anchoring)
    audit_key.csv       Haiku training labels + current DeBERTa predictions, keyed by sample_id (keep private)
    audit_template.csv  the columns the auditor fills in
Groups: "random" (700, simple random sample of the training pool: unbiased label-quality estimate) and
targeted groups (300) for known weak spots. Report accuracy on "random" separately from the targeted groups.
"""
import argparse
import json
import re
import sqlite3

import pandas as pd

from src import config

OUT = config.DB_PATH.parent / "labels" / "audit_v1"
TOPICS = ["maintenance_repairs", "unit_facilities", "elevators_access", "pests_mold", "noise", "cleanliness",
          "safety_security", "parking", "staff_management", "leasing_process", "fees_deposit", "amenities",
          "unit_building", "location"]
TOUR = re.compile(r"\btour(?:ed|ing)?\b", re.I)
TARGETS = [  # (group, size, filter on the labeled frame)
    ("long_review", 60, lambda d: d.text.str.len() > 1100),
    ("tour_praise", 60, lambda d: d.text.str.contains(TOUR) & d.review_type.isin(["staff_shoutout", "prospective"])),
    ("angry_1star_many_topics", 30, lambda d: (d.rating == 1) & (d.n_neg >= 4)),
    ("rare_elevators_pos", 30, lambda d: d.elevators_access == "pos"),
    ("rare_parking_pos", 30, lambda d: d.parking == "pos"),
    ("rare_pests_pos", 30, lambda d: d.pests_mold == "pos"),
    ("rare_location_neg", 30, lambda d: d.location == "neg"),
    ("rare_unit_facilities_pos", 30, lambda d: d.unit_facilities == "pos"),
]


def main(pool: str, labels: str, n_random: int, seed: int) -> None:
    df = pd.read_csv(pool)
    lab = pd.DataFrame([json.loads(line) for line in open(labels, encoding="utf-8").read().split("\n") if line.strip()])
    lab = pd.concat([lab[["review_id", "review_type"]],
                     pd.DataFrame(lab.topics.tolist()).reindex(columns=TOPICS)], axis=1)
    d = df.merge(lab, on="review_id", how="inner")
    d[TOPICS] = d[TOPICS].fillna("none")
    d["n_neg"] = (d[TOPICS] == "neg").sum(axis=1)

    picked = d.sample(n=n_random, random_state=seed).assign(group="random")
    rest = d.drop(picked.index)
    parts = [picked]
    for group, size, cond in TARGETS:
        cand = rest[cond(rest)]
        take = cand.sample(n=min(size, len(cand)), random_state=seed).assign(group=group)
        parts.append(take)
        rest = rest.drop(take.index)
    s = pd.concat(parts).sample(frac=1, random_state=seed).reset_index(drop=True)  # shuffle: groups not in order
    s.insert(0, "sample_id", [f"A{i + 1:04d}" for i in range(len(s))])

    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    q = ",".join("?" * len(s))
    deb_type = dict(conn.execute(f"SELECT review_id, review_type FROM review_labels WHERE review_id IN ({q})",
                                 list(s.review_id)))
    deb = {}
    for rid, topic, label in conn.execute(f"SELECT review_id, topic, label FROM review_topics WHERE review_id IN ({q})",
                                          list(s.review_id)):
        deb[(rid, topic)] = label
    conn.close()

    OUT.mkdir(parents=True, exist_ok=True)
    s[["sample_id", "rating", "property_name", "text"]].to_csv(OUT / "audit_input.csv", index=False,
                                                                        encoding="utf-8-sig")
    key = s[["sample_id", "review_id", "place_id", "split", "group", "rating", "review_type", *TOPICS]].rename(
        columns={"review_type": "haiku_review_type", **{t: f"haiku_{t}" for t in TOPICS}})
    key["deberta_review_type"] = s.review_id.map(deb_type)
    for t in TOPICS:
        key[f"deberta_{t}"] = [deb.get((rid, t)) for rid in s.review_id]
    key.to_csv(OUT / "audit_key.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(columns=["sample_id", "review_type", *TOPICS, "notes"]).to_csv(
        OUT / "audit_template.csv", index=False, encoding="utf-8-sig")
    print(s.group.value_counts().to_string())
    print(f"{len(s)} samples ({key.deberta_review_type.notna().sum()} with DeBERTa predictions) -> {OUT}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pool", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--n-random", type=int, default=700)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    main(a.pool, a.labels, a.n_random, a.seed)
