"""Metrics shared by training (validation), the baseline and the final evaluation."""
import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support

from src.labeling.schema import REVIEW_TYPES, TOPICS


def topic_scores(y_true, y_pred, weight=None) -> dict:
    """Precision / recall / F1 of pos and of neg for one topic, plus their mean (the topic's macro F1)."""
    p, r, f, n = precision_recall_fscore_support(
        y_true, y_pred, labels=["pos", "neg"], sample_weight=weight, zero_division=0)
    support = [int((np.asarray(y_true) == c).sum()) for c in ("pos", "neg")]  # unweighted counts
    out = {}
    for i, c in enumerate(("pos", "neg")):
        out.update({f"{c}_p": p[i], f"{c}_r": r[i], f"{c}_f1": f[i], f"{c}_n": support[i]})
    present = [f[i] for i in range(2) if support[i] > 0]
    out["macro_f1"] = float(np.mean(present)) if present else float("nan")
    return out


def score(gold: pd.DataFrame, pred: pd.DataFrame, weight=None) -> dict:
    """gold / pred: aligned frames with review_type and one column per topic (none / pos / neg)."""
    res = {
        "n": len(gold),
        "type_acc": float(np.average(gold["review_type"].values == pred["review_type"].values, weights=weight)),
        "type_macro_f1": float(f1_score(gold["review_type"], pred["review_type"], labels=list(REVIEW_TYPES),
                                        average="macro", sample_weight=weight, zero_division=0)),
        "type_confusion": confusion_matrix(gold["review_type"], pred["review_type"], labels=list(REVIEW_TYPES),
                                           sample_weight=weight).tolist(),
        "topics": {t: topic_scores(gold[t].values, pred[t].values, weight) for t in TOPICS},
    }
    res["mean_topic_macro_f1"] = float(np.nanmean([v["macro_f1"] for v in res["topics"].values()]))
    return res


def report_markdown(res: dict, title: str) -> str:
    lines = [f"### {title}", "",
             f"n = {res['n']}; review type accuracy **{res['type_acc']:.3f}**, macro F1 {res['type_macro_f1']:.3f}; "
             f"mean topic macro F1 **{res['mean_topic_macro_f1']:.3f}**", "",
             "Review type confusion (rows = gold, columns = predicted):", "",
             "| gold \\ pred | " + " | ".join(REVIEW_TYPES) + " |",
             "|---|" + "---|" * len(REVIEW_TYPES)]
    for name, row in zip(REVIEW_TYPES, res["type_confusion"]):
        lines.append(f"| {name} | " + " | ".join(f"{v:.0f}" if float(v).is_integer() else f"{v:.1f}" for v in row) + " |")
    lines += ["", "| topic | pos F1 | pos P | pos R | n pos | neg F1 | neg P | neg R | n neg | macro F1 |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for t, s in res["topics"].items():
        lines.append(f"| {t} | {s['pos_f1']:.2f} | {s['pos_p']:.2f} | {s['pos_r']:.2f} | {s['pos_n']} "
                     f"| {s['neg_f1']:.2f} | {s['neg_p']:.2f} | {s['neg_r']:.2f} | {s['neg_n']} | {s['macro_f1']:.2f} |")
    return "\n".join(lines) + "\n"
