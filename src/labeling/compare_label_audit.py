"""Compare the independent GPT audit with the Haiku training labels and DeBERTa predictions.

    python -m src.labeling.compare_label_audit

Inputs in data/processed/labels/audit_v1/: audit_output.csv (GPT, blind), audit_key.csv (Haiku + DeBERTa),
audit_input.csv (text). GPT is treated as the reference only for the numbers below; it is not gold. Where GPT and
Haiku disagree, a person decides (disagreements.csv).

Outputs:
    audit_report.md      agreement / kappa / F1 per field, random group separately from the targeted groups
    disagreements.csv    one row per (review, field) where Haiku != GPT, with DeBERTa, text and an empty
                         `adjudication` column (fill with haiku / gpt / other value)
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score, f1_score

from src.labeling.sample_label_audit import OUT, TOPICS

TYPES = ["lived_experience", "prospective", "staff_shoutout", "generic"]
VALUES = {"review_type": set(TYPES), **{t: {"none", "pos", "neg"} for t in TOPICS}}
FIELDS = ["review_type", *TOPICS]
SOURCES = ["gpt", "haiku", "deberta"]


def load(folder: Path) -> pd.DataFrame:
    gpt = pd.read_csv(folder / "audit_output.csv", encoding="utf-8-sig", dtype=str)
    key = pd.read_csv(folder / "audit_key.csv", encoding="utf-8-sig", dtype={"rating": int})
    text = pd.read_csv(folder / "audit_input.csv", encoding="utf-8-sig")[["sample_id", "property_name", "text"]]
    gpt = gpt.rename(columns={f: f"gpt_{f}" for f in FIELDS}).rename(columns={"notes": "gpt_notes"})
    d = key.merge(gpt, on="sample_id", how="left").merge(text, on="sample_id", how="left")
    for f in FIELDS:
        for s in SOURCES:
            d[f"{s}_{f}"] = d[f"{s}_{f}"].fillna("none" if f in TOPICS else "").str.strip()
    return d


def validate(d: pd.DataFrame) -> list[str]:
    problems = []
    missing = d.gpt_review_type.eq("").sum()
    if missing:
        problems.append(f"{missing} samples have no GPT row")
    for f in FIELDS:
        bad = ~d[f"gpt_{f}"].isin(VALUES[f])
        if bad.any():
            problems.append(f"{f}: {bad.sum()} invalid values {sorted(d.loc[bad, f'gpt_{f}'].unique())[:5]}")
    others = [t for t in TOPICS if t != "staff_management"]
    generic = d.gpt_review_type.eq("generic") & (d[[f"gpt_{t}" for t in TOPICS]] != "none").any(axis=1)
    shout = d.gpt_review_type.eq("staff_shoutout") & (
        (d[[f"gpt_{t}" for t in others]] != "none").any(axis=1) | d.gpt_staff_management.eq("none"))
    if generic.any():
        problems.append(f"{generic.sum()} generic reviews with topics: {list(d.sample_id[generic][:10])}")
    if shout.any():
        problems.append(f"{shout.sum()} staff_shoutout reviews breaking the rule: {list(d.sample_id[shout][:10])}")
    return problems


def kappa(a: pd.Series, b: pd.Series) -> float:
    if a.nunique() == 1 and b.nunique() == 1:
        return float("nan")  # both constant: kappa undefined
    return cohen_kappa_score(a, b)


def pos_neg_f1(ref: pd.Series, pred: pd.Series) -> tuple[float, float]:
    """F1 of pos and neg with `ref` as reference (0 when neither side has the class)."""
    out = []
    for c in ("pos", "neg"):
        if not (ref.eq(c).any() or pred.eq(c).any()):
            out.append(np.nan)
        else:
            out.append(f1_score(ref.eq(c), pred.eq(c), zero_division=0))
    return tuple(out)


def field_table(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for f in FIELDS:
        g, h, m = d[f"gpt_{f}"], d[f"haiku_{f}"], d[f"deberta_{f}"]
        row = {"field": f,
               "agree_haiku_gpt": (h == g).mean(), "kappa_haiku_gpt": kappa(h, g),
               "agree_deberta_gpt": (m == g).mean(), "kappa_deberta_gpt": kappa(m, g),
               "agree_deberta_haiku": (m == h).mean()}
        if f in TOPICS:
            for name, s in (("gpt", g), ("haiku", h), ("deberta", m)):
                row[f"pos_{name}"] = s.eq("pos").mean()
                row[f"neg_{name}"] = s.eq("neg").mean()
            row["f1pos_haiku"], row["f1neg_haiku"] = pos_neg_f1(g, h)
            row["f1pos_deberta"], row["f1neg_deberta"] = pos_neg_f1(g, m)
        rows.append(row)
    return pd.DataFrame(rows).set_index("field")


def summary(d: pd.DataFrame) -> dict:
    topic_f1 = {}
    for s in ("haiku", "deberta"):
        vals = [v for t in TOPICS for v in pos_neg_f1(d[f"gpt_{t}"], d[f"{s}_{t}"]) if not np.isnan(v)]
        topic_f1[s] = float(np.mean(vals))
    exact = {s: (d[[f"{s}_{f}" for f in FIELDS]].values == d[[f"gpt_{f}" for f in FIELDS]].values).all(axis=1).mean()
             for s in ("haiku", "deberta")}
    return {"n": len(d), "type_acc_haiku": (d.haiku_review_type == d.gpt_review_type).mean(),
            "type_acc_deberta": (d.deberta_review_type == d.gpt_review_type).mean(),
            "topic_f1_haiku": topic_f1["haiku"], "topic_f1_deberta": topic_f1["deberta"],
            "exact_haiku": exact["haiku"], "exact_deberta": exact["deberta"]}


def inherited(d: pd.DataFrame) -> dict:
    """Of DeBERTa's disagreements with GPT, how many repeat Haiku's label (error learned from training labels)."""
    n_err = n_same = 0
    for f in FIELDS:
        err = d[f"deberta_{f}"] != d[f"gpt_{f}"]
        n_err += err.sum()
        n_same += (err & (d[f"deberta_{f}"] == d[f"haiku_{f}"])).sum()
    return {"deberta_field_errors": int(n_err), "same_as_haiku": int(n_same)}


def target_check(d: pd.DataFrame) -> pd.DataFrame:
    """For targeted rare-label groups: share of Haiku's target label that GPT confirms."""
    rows = []
    for group, sub in d[d.group != "random"].groupby("group"):
        row = {"group": group, "n": len(sub),
               "type_agree": (sub.haiku_review_type == sub.gpt_review_type).mean()}
        if group.startswith("rare_"):
            topic, label = group[5:].rsplit("_", 1)
            topic = {"elevators": "elevators_access", "pests": "pests_mold"}.get(topic, topic)
            row["target"] = f"{topic}={label}"
            row["gpt_confirms"] = (sub[f"gpt_{topic}"] == label).mean()
            row["gpt_none"] = (sub[f"gpt_{topic}"] == "none").mean()
            row["deberta_has"] = (sub[f"deberta_{topic}"] == label).mean()
        rows.append(row)
    return pd.DataFrame(rows).set_index("group")


def disagreements(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, r in d.iterrows():
        for f in FIELDS:
            if r[f"haiku_{f}"] != r[f"gpt_{f}"]:
                rows.append({"sample_id": r.sample_id, "group": r.group, "rating": r.rating,
                             "property_name": r.property_name, "field": f,
                             "haiku": r[f"haiku_{f}"], "gpt": r[f"gpt_{f}"], "deberta": r[f"deberta_{f}"],
                             "review_type_haiku": r.haiku_review_type, "review_type_gpt": r.gpt_review_type,
                             "gpt_notes": r.gpt_notes, "text": r.text, "adjudication": ""})
    return pd.DataFrame(rows)


def fmt(df: pd.DataFrame) -> str:
    """Markdown table without the optional tabulate dependency."""
    def cell(v):
        if isinstance(v, (float, np.floating)):
            return "" if np.isnan(v) else f"{v:.3f}"
        return str(v)
    head = [str(df.index.name or ""), *map(str, df.columns)]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join([str(i), *map(cell, row)]) + " |" for i, row in zip(df.index, df.values)]
    return "\n".join(out)


def main(folder: Path) -> None:
    d = load(folder)
    problems = validate(d)
    rnd, tgt = d[d.group == "random"], d[d.group != "random"]
    lines = ["# Label audit v1: GPT (blind) vs Haiku training labels vs DeBERTa", "",
             "GPT is the reference for the numbers below, not gold: disagreements need a human decision.", "",
             "## Validation of GPT output", ""]
    lines += [f"- {p}" for p in problems] or ["- OK: all values allowed, consistency rules hold"]
    lines += ["", f"- GPT rows with `unsure` in notes: {d.gpt_notes.fillna('').str.contains('unsure').sum()}", ""]

    lines += ["## Summary", ""]
    lines.append(fmt(pd.DataFrame({"random (unbiased)": summary(rnd), "targeted": summary(tgt),
                                   "all": summary(d)})))
    lines += ["", "topic_f1 = macro F1 over pos/neg of the 14 topics with GPT as reference (same metric as the "
              "handover's 0.769 / 0.896); exact = all 15 fields equal.", ""]

    inh = inherited(rnd)
    lines += ["## Errors DeBERTa learned from Haiku (random group)", "",
              f"DeBERTa disagrees with GPT on {inh['deberta_field_errors']} fields; "
              f"{inh['same_as_haiku']} of them ({inh['same_as_haiku'] / max(inh['deberta_field_errors'], 1):.0%}) "
              "repeat Haiku's training label.", ""]

    lines += ["## Review type confusion (random group, rows = Haiku, columns = GPT)", ""]
    lines.append(fmt(pd.crosstab(rnd.haiku_review_type, rnd.gpt_review_type)))
    lines += ["", "## Per field (random group)", ""]
    ft = field_table(rnd)
    lines.append(fmt(ft[["agree_haiku_gpt", "kappa_haiku_gpt", "agree_deberta_gpt", "kappa_deberta_gpt",
                         "agree_deberta_haiku"]]))
    lines += ["", "## Topic prevalence and F1 (random group)", "",
              "Share of reviews labeled pos / neg by each source; F1 with GPT as reference.", ""]
    lines.append(fmt(ft.loc[TOPICS, ["pos_gpt", "pos_haiku", "pos_deberta", "neg_gpt", "neg_haiku",
                                     "neg_deberta", "f1pos_haiku", "f1neg_haiku", "f1pos_deberta",
                                     "f1neg_deberta"]]))
    lines += ["", "## Targeted groups", ""]
    lines.append(fmt(target_check(d)))
    lines += ["", "## Per field (targeted groups)", ""]
    lines.append(fmt(field_table(tgt)[["agree_haiku_gpt", "kappa_haiku_gpt", "agree_deberta_gpt"]]))

    (folder / "audit_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    dis = disagreements(d)
    dis.to_csv(folder / "disagreements.csv", index=False, encoding="utf-8-sig")
    print("\n".join(lines))
    print(f"\n{len(dis)} disagreements in {dis.sample_id.nunique()} reviews -> {folder / 'disagreements.csv'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--folder", type=Path, default=OUT)
    main(ap.parse_args().folder)
