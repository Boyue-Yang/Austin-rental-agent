"""Draw the pool of reviews that the LLM will label for training DeBERTa (Step 3 of docs/labeling_and_training.md).

- Population: load_google_reviews() (48,090 English Google reviews), minus all gold reviews and minus any
  review whose normalized text equals a gold text (so "Great place!" in gold can't leak into training).
- Exact-duplicate texts inside the pool are kept once (they would only repeat the same label).
- Allocation by stars: all 2-4 star reviews, --n1 one-star, --n5 five-star (defaults from the doc: 5,000 / 5,500).
- Split by property, not by review: --val-frac of properties go to `val`, so no property is in both splits.
- Fixed seed.

Usage:
    python -m src.labeling.build_train_pool
Output: data/processed/labels/train_pool_v1.csv
    review_id, place_id, property_name, postal_code, rating, split, text
"""
import argparse
import random

import pandas as pd

from src.analysis.text import load_google_reviews
from src.labeling.common import GOLD_DIR, LABELS_DIR


def norm_text(s: str) -> str:
    return " ".join(s.lower().split())


def main(n1: int, n5: int, val_frac: float, seed: int, gold: str, out_name: str) -> None:
    df = load_google_reviews()
    gold_meta = pd.read_csv(GOLD_DIR / f"{gold}.csv", encoding="utf-8-sig", dtype={"review_id": str})
    gold_texts = set(gold_meta["text"].map(norm_text))
    n_all = len(df)
    df["_key"] = df["text"].map(norm_text)
    df = df[~df["review_id"].isin(gold_meta["review_id"]) & ~df["_key"].isin(gold_texts)]
    n_after_gold = len(df)
    df = df.drop_duplicates("_key")
    print(f"{n_all} reviews; {n_all - n_after_gold} removed as gold or gold-identical text; "
          f"{n_after_gold - len(df)} duplicate texts dropped; {len(df)} left")

    rng = random.Random(seed)
    parts = []
    for stars, n in [(1, n1), (2, None), (3, None), (4, None), (5, n5)]:
        idx = df.index[df["rating"] == stars].tolist()
        rng.shuffle(idx)
        parts.append(df.loc[idx if n is None else idx[:n]])
        if n is not None and len(idx) < n:
            print(f"warning: only {len(idx)} {stars}-star reviews available")
    pool = pd.concat(parts)

    places = sorted(pool["place_id"].unique())
    rng.shuffle(places)
    val_places = set(places[: round(len(places) * val_frac)])
    pool["split"] = pool["place_id"].map(lambda p: "val" if p in val_places else "train")
    pool = pool.sample(frac=1, random_state=seed).reset_index(drop=True)

    LABELS_DIR.mkdir(parents=True, exist_ok=True)
    path = LABELS_DIR / f"{out_name}.csv"
    cols = ["review_id", "place_id", "property_name", "postal_code", "rating", "split", "text"]
    pool[cols].to_csv(path, index=False, encoding="utf-8-sig")

    print(pd.crosstab(pool["rating"], pool["split"], margins=True))
    print(f"properties: {pool['place_id'].nunique()} ({len(val_places)} val)")
    print(f"median text length {pool['text'].str.len().median():.0f} chars; "
          f"total {pool['text'].str.len().sum() / 1e6:.2f}M chars")
    print(f"-> {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n1", type=int, default=5000)
    ap.add_argument("--n5", type=int, default=5500)
    ap.add_argument("--val-frac", type=float, default=0.10)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--gold", default="gold_v1")
    ap.add_argument("--out-name", default="train_pool_v1")
    args = ap.parse_args()
    main(args.n1, args.n5, args.val_frac, args.seed, args.gold, args.out_name)
