"""Label reviews with Claude following the annotation guideline (Steps 2-3 of docs/labeling_and_training.md).

Usage:
    python -m src.labeling.llm_label --split dev --limit 5 --max-cost 0.05          # smoke test
    python -m src.labeling.llm_label --split dev --max-cost 1                       # 100 dev reviews
    python -m src.labeling.llm_label --split dev --model claude-sonnet-5-5 --max-cost 2
    python -m src.labeling.llm_label --input data/processed/labels/train_pool_v1.csv --max-cost 20 --workers 8

- Prompt: sections 3-6 of docs/annotation_guideline.md (v1.2, dev ids stripped) plus CLARIFICATIONS, as a cached system prompt; the user turn carries the
  star rating, property name and review text (what the human annotator sees).
- Output is constrained to a JSON schema (structured outputs), then checked with consistency_errors();
  one retry on a rule violation that tells the model what was wrong, then the violation is logged.
- Raw responses are cached in data/raw/llm_labels/<model>/<LABEL_SCHEMA_VERSION>-<PROMPT_VERSION>/<review_id>.json,
  so reruns are free and only uncached reviews cost money. --max-cost caps the spend of one run (new calls only).
- The model does not return `short`: it is computed here (review has <= SHORT_MAX_WORDS words).
- Needs ANTHROPIC_API_KEY in .env.

Writes, from everything cached for the requested reviews:
    --split dev|test -> data/processed/predictions/llm_<model>_<split>.csv (same columns as gold labels)
    --input <csv>    -> data/processed/labels/llm_train_v1.jsonl (rules-violating labels dropped)
"""
import argparse
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import anthropic
import pandas as pd

from src import config
from src.labeling.common import LABELS_DIR, LLM_RAW_DIR, PRED_COLUMNS, PRED_DIR, gold_frame
from src.labeling.schema import LABEL_SCHEMA_VERSION, REVIEW_TYPES, TOPICS, consistency_errors

GUIDELINE = config.ROOT / "docs" / "annotation_guideline.md"
# Bump when the prompt changes. Responses are cached per model, label schema version and prompt version.
PROMPT_VERSION = "p5"  # p5: guideline v1.2 with move-out = leasing + fees, appearance words = unit_building
# A review this short (in words) is flagged `short` in the outputs (computed here, not by the model).
SHORT_MAX_WORDS = 10

# USD per million tokens: input, output, cache read. Cache writes (5-minute TTL) cost 1.25x input.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}

SCHEMA = {
    "type": "object",
    "properties": {
        "review_type": {"type": "string", "enum": list(REVIEW_TYPES)},
        "topics": {
            "type": "object",
            "properties": {t: {"type": "string", "enum": ["none", "pos", "neg"]} for t in TOPICS},
            "required": list(TOPICS),
            "additionalProperties": False,
        },
    },
    "required": ["review_type", "topics"],
    "additionalProperties": False,
}


# Rules decided in the dev review that are not written in the guideline itself.
CLARIFICATIONS = """\
## Clarifications
- "Enjoyed working with the leasing agents / onboarding team" -> `leasing_process = pos` and `staff_management = pos`.
- Pest or rodent droppings -> `pests_mold = neg` and `cleanliness = neg`.
- Complaining that there are no rent concessions / specials -> `fees_deposit = neg`.
- When a lease term itself is the problem (a policy in the lease the author objects to) -> `leasing_process = neg`."""


def guideline_rules() -> str:
    """Sections 3-6 of the guideline, without the dev sample_id references (they mean nothing to the model)."""
    text = GUIDELINE.read_text(encoding="utf-8")
    text = text[text.index("## 3. Review type"):text.index("## 7.")].strip()
    text = re.sub(r" \(G\d{4}(?:, G\d{4})*\)", "", text)  # "... (G0022)." / "... (G0015, G0054, G0056)."
    return re.sub(r", G\d{4}(?=\))", "", text)      # "(... → `pos`, G0062)"


def system_prompt() -> str:
    return (
        "You label apartment reviews from Google Maps (Austin, Texas) for a housing research project.\n"
        "Apply the annotation guideline below exactly, even where you would personally judge a case differently.\n"
        f"For each review, return the review type and, for every one of the {len(TOPICS)} topics, `pos`, `neg` or `none`\n"
        "(`none` = not mentioned, or mentioned without a judgment; this is the guideline's 'empty').\n"
        "The star rating and property name are context only: every label must be supported by the review text.\n"
        "Check the type constraints before answering: `generic` has no topics; `staff_shoutout` has only\n"
        "`staff_management`, and it is `pos` or `neg`.\n\n"
        f"The {len(TOPICS)} topics are: {', '.join(TOPICS)}.\n\n"
        "<guideline>\n" + guideline_rules() + "\n\n" + CLARIFICATIONS + "\n</guideline>"
    )


def is_short(text: str) -> bool:
    return len(str(text).split()) <= SHORT_MAX_WORDS


def user_message(r) -> str:
    return f"Stars: {int(r.rating)}\nProperty: {r.property_name}\nReview:\n{r.text}"


def call_cost(model: str, usage: dict) -> float:
    pin, pout, pread = PRICES[model]
    return (usage.get("input_tokens", 0) * pin
            + (usage.get("cache_creation_input_tokens") or 0) * pin * 1.25
            + (usage.get("cache_read_input_tokens") or 0) * pread
            + usage.get("output_tokens", 0) * pout) / 1e6


def parse(message) -> dict:
    text = next(b.text for b in message.content if b.type == "text")
    data = json.loads(text)
    return {"review_type": data["review_type"],
            "topics": {t: None if v == "none" else v for t, v in data["topics"].items()}}


class Labeler:
    def __init__(self, model: str, effort: str, max_cost: float):
        if model not in PRICES:
            raise SystemExit(f"no price for {model}; add it to PRICES")
        if not config.os.getenv("ANTHROPIC_API_KEY"):
            raise SystemExit("ANTHROPIC_API_KEY is not set: add it to .env")
        self.client = anthropic.Anthropic(max_retries=4)
        self.model, self.effort, self.max_cost = model, effort, max_cost
        self.system = system_prompt()
        self.spent, self.lock, self.stop = 0.0, threading.Lock(), threading.Event()
        self.cache_dir = LLM_RAW_DIR / model / f"{LABEL_SCHEMA_VERSION}-{PROMPT_VERSION}"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def request(self, messages):
        return self.client.messages.create(
            model=self.model,
            max_tokens=4000,
            system=[{"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}],
            messages=messages,
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        )

    def label(self, r) -> dict | None:
        path = self.cache_dir / f"{r.review_id}.json"
        if path.exists():
            return json.loads(path.read_text())
        if self.stop.is_set():
            return None
        messages = [{"role": "user", "content": user_message(r)}]
        attempts, cost, errors, result = [], 0.0, [], None
        for attempt in range(2):
            msg = self.request(messages)
            usage = msg.usage.to_dict()
            cost += call_cost(self.model, usage)
            attempts.append({"stop_reason": msg.stop_reason, "usage": usage, "content": msg.to_dict()["content"]})
            if msg.stop_reason == "refusal":
                errors = ["refusal"]
                break
            try:
                result = parse(msg)
            except (StopIteration, json.JSONDecodeError, KeyError) as e:
                errors = [f"unparseable response ({type(e).__name__}, stop_reason {msg.stop_reason})"]
                break
            errors = consistency_errors(result["review_type"], result["topics"])
            if not errors:
                break
            if attempt == 0:  # one retry, telling the model what was wrong
                text = next(b.text for b in msg.content if b.type == "text")
                messages += [{"role": "assistant", "content": text},
                             {"role": "user", "content": "Your answer breaks the guideline's type constraints: "
                              + "; ".join(errors) + ". Re-read the review and answer again."}]
        record = {"review_id": r.review_id, "model": self.model, "effort": self.effort,
                  "label_schema_version": LABEL_SCHEMA_VERSION, "prompt_version": PROMPT_VERSION, "label": result, "errors": errors,
                  "cost_usd": round(cost, 6), "attempts": attempts}
        path.write_text(json.dumps(record, ensure_ascii=False, indent=1))
        with self.lock:
            self.spent += cost
            if self.spent >= self.max_cost:
                self.stop.set()
        return record


def run(df: pd.DataFrame, labeler: Labeler, workers: int) -> dict:
    records, t0 = {}, time.time()
    todo = [r for r in df.itertuples() if not (labeler.cache_dir / f"{r.review_id}.json").exists()]
    print(f"{len(df)} reviews, {len(df) - len(todo)} already cached, {len(todo)} to label "
          f"with {labeler.model} (effort {labeler.effort}), max ${labeler.max_cost:.2f}", flush=True)
    if len(todo) > 1:  # one request first, so the concurrent ones read the cached system prompt
        labeler.label(todo[0])
        todo_rest = todo[1:]
    else:
        todo_rest = todo
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(labeler.label, r) for r in todo_rest]
        for i, f in enumerate(as_completed(futures), 1):
            f.result()
            if i % 50 == 0 or i == len(futures):
                print(f"  {i + len(todo) - len(todo_rest)}/{len(todo)}  ${labeler.spent:.3f}  {time.time() - t0:.0f}s", flush=True)
    if labeler.stop.is_set():
        print(f"stopped: --max-cost ${labeler.max_cost:.2f} reached")
    for r in df.itertuples():
        path = labeler.cache_dir / f"{r.review_id}.json"
        if path.exists():
            records[r.review_id] = json.loads(path.read_text())
    new = [records[r.review_id] for r in todo if r.review_id in records]
    if new:
        tot = lambda k: sum(a["usage"].get(k, 0) for rec in new for a in rec["attempts"])
        n = len(new)
        print(f"this run: {n} reviews, ${labeler.spent:.4f} (${labeler.spent / n * 1000:.2f} per 1,000 reviews); "
              f"tokens per review: input {tot('input_tokens') / n:.0f}, cache write {tot('cache_creation_input_tokens') / n:.0f}, "
              f"cache read {tot('cache_read_input_tokens') / n:.0f}, output {tot('output_tokens') / n:.0f}; "
              f"retries {sum(len(rec['attempts']) > 1 for rec in new)}")
    bad = {k: v["errors"] for k, v in records.items() if v["errors"]}
    print(f"{len(records)} labeled, {len(bad)} with remaining errors")
    for k, v in list(bad.items())[:10]:
        print(f"  {k}: {'; '.join(v)}")
    return records


def main(args) -> None:
    labeler = Labeler(args.model, args.effort, args.max_cost)
    if args.split:
        df = gold_frame(split=args.split)
    else:
        df = pd.read_csv(args.input, encoding="utf-8-sig", dtype={"review_id": str})
    if args.limit:
        df = df.head(args.limit)
    records = run(df, labeler, args.workers)

    ok = [(r, records[r.review_id]) for r in df.itertuples()
          if r.review_id in records and records[r.review_id]["label"] and not records[r.review_id]["errors"]]
    if args.split:
        # Every labeled review counts in evaluation, including rule violations (they are real mistakes).
        rows = [{"review_id": r.review_id, "review_type": rec["label"]["review_type"],
                 **{t: rec["label"]["topics"][t] or "none" for t in TOPICS}, "short": is_short(r.text)}
                for r in df.itertuples() if (rec := records.get(r.review_id)) and rec["label"]]
        PRED_DIR.mkdir(parents=True, exist_ok=True)
        path = PRED_DIR / f"llm_{args.model}_{args.split}.csv"
        pd.DataFrame(rows, columns=[*PRED_COLUMNS, "short"]).to_csv(path, index=False, encoding="utf-8-sig")
    else:
        LABELS_DIR.mkdir(parents=True, exist_ok=True)
        path = LABELS_DIR / args.out
        with path.open("w", encoding="utf-8") as f:
            for r, rec in ok:
                f.write(json.dumps({"review_id": r.review_id, "place_id": r.place_id, "split": r.split,
                                    "rating": int(r.rating), "property_name": r.property_name, "text": r.text,
                                    "review_type": rec["label"]["review_type"], "topics": rec["label"]["topics"],
                                    "short": is_short(r.text), "model": rec["model"],
                                    "label_schema_version": rec["label_schema_version"],
                                    "prompt_version": rec["prompt_version"]}, ensure_ascii=False) + "\n")
        print(f"{len(ok)} of {len(df)} reviews written (rest: not labeled yet or rules still violated)")
    print(f"-> {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--split", choices=["dev", "test"], help="gold reviews of this split")
    src.add_argument("--input", type=Path, help="CSV with review_id, place_id, split, rating, property_name, text")
    ap.add_argument("--model", default="claude-haiku-5-5", choices=list(PRICES))
    ap.add_argument("--effort", default="low", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--max-cost", type=float, required=True, help="USD cap for new API calls in this run")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default="llm_train_v1.jsonl")
    main(ap.parse_args())
