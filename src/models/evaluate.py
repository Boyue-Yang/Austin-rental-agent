"""Compare systems against the human gold labels (Step 5 of docs/labeling_and_training.md).

Usage:
    python -m src.models.evaluate --split dev  llm=data/processed/predictions/llm_<model>_dev.csv
    python -m src.models.evaluate --split test --final \\
        baseline=data/processed/predictions/baseline_test.csv \\
        llm=data/processed/predictions/llm_<model>_test.csv \\
        deberta=data/processed/predictions/deberta_test.csv

Each prediction CSV has review_id, review_type and one column per topic (none / pos / neg).
The test split is evaluated only with --final: run it once, at the end, for every system together.
Reports review type accuracy / macro F1 / confusion, per-topic pos and neg P/R/F1 with gold counts,
mean topic macro F1, all unweighted and weighted by the sampling weight (the real rating mix),
and the rule-violation rate of the predictions. Wrong predictions go to a CSV for error analysis.
Output: docs/eval_<split>.md and data/processed/predictions/errors_<system>_<split>.csv
"""
import argparse
from pathlib import Path

import pandas as pd

from src import config
from src.labeling.common import GOLD_DIR, PRED_COLUMNS, PRED_DIR
from src.labeling.schema import TOPICS, consistency_errors
from src.models.metrics import report_markdown, score


def violations(pred: pd.DataFrame) -> float:
    bad = sum(bool(consistency_errors(r["review_type"], {t: None if r[t] == "none" else r[t] for t in TOPICS}))
              for _, r in pred.iterrows())
    return bad / len(pred)


def main(args) -> None:
    if args.split == "test" and not args.final:
        raise SystemExit("the test split is evaluated once, at the end: pass --final when that is the intent")
    gold = pd.read_csv(args.gold_labels, encoding="utf-8-sig", dtype={"review_id": str})
    gold = gold[gold["split"] == args.split].reset_index(drop=True)
    if gold.empty:
        raise SystemExit(f"no labeled {args.split} reviews in {args.gold_labels}")
    meta = pd.read_csv(GOLD_DIR / "gold_v1.csv", encoding="utf-8-sig", dtype={"review_id": str})
    meta = meta[["review_id", "sample_id", "rating", "property_name", "text"]]

    sections = [f"# Evaluation on the gold {args.split} split\n",
                f"{len(gold)} labeled gold reviews ({args.gold_labels.name}).\n"]
    summary = []
    for spec in args.systems:
        name, path = spec.split("=", 1)
        pred = pd.read_csv(path, encoding="utf-8-sig", dtype={"review_id": str})[PRED_COLUMNS]
        merged = gold.merge(pred, on="review_id", how="left", suffixes=("", "_pred"))
        missing = merged["review_type_pred"].isna().sum()
        if missing:
            print(f"{name}: {missing} gold reviews have no prediction; counted as wrong")
        p = merged[[c + "_pred" for c in PRED_COLUMNS[1:]]].fillna("none")
        p.columns = PRED_COLUMNS[1:]
        p.loc[merged["review_type_pred"].isna(), "review_type"] = "missing"
        g = merged[PRED_COLUMNS[1:]]
        res, res_w = score(g, p), score(g, p, weight=merged["weight"].to_numpy())
        viol = violations(p[p["review_type"] != "missing"]) if (p["review_type"] != "missing").any() else float("nan")
        summary.append((name, res, res_w, viol, missing))
        sections += [f"## {name}\n", f"Predictions: `{path}`; rule violations {viol:.1%}; missing {missing}\n",
                     report_markdown(res, "Unweighted"), report_markdown(res_w, "Weighted by sampling weight")]

        wrong = []
        for i in range(len(g)):
            diff = [c for c in PRED_COLUMNS[1:] if g.iloc[i][c] != p.iloc[i][c]]
            if diff:
                wrong.append({"review_id": merged.loc[i, "review_id"], "fields": ", ".join(
                    f"{c}: {g.iloc[i][c]} -> {p.iloc[i][c]}" for c in diff)})
        errs = pd.DataFrame(wrong, columns=["review_id", "fields"]).merge(meta, on="review_id", how="left")
        PRED_DIR.mkdir(parents=True, exist_ok=True)
        errs.to_csv(PRED_DIR / f"errors_{name}_{args.split}.csv", index=False, encoding="utf-8-sig")

    head = ["| system | type acc | type macro F1 | mean topic macro F1 | weighted type acc | weighted topic F1 | violations |",
            "|---|---|---|---|---|---|---|"]
    head += [f"| {n} | {r['type_acc']:.3f} | {r['type_macro_f1']:.3f} | {r['mean_topic_macro_f1']:.3f} | "
             f"{w['type_acc']:.3f} | {w['mean_topic_macro_f1']:.3f} | {v:.1%} |" for n, r, w, v, _ in summary]
    sections.insert(2, "\n".join(head) + "\n")
    text = "\n".join(sections)
    print("\n".join(head))
    out = args.out or config.ROOT / "docs" / f"eval_{args.split}.md"
    out.write_text(text, encoding="utf-8")
    print(f"-> {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("systems", nargs="+", help="name=path/to/predictions.csv")
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--gold-labels", type=Path, default=GOLD_DIR / "gold_v1_labels.csv")
    ap.add_argument("--out", type=Path)
    main(ap.parse_args())
