"""Run the post-training steps of docs/labeling_and_training.md in one go, stopping at the first failure.

Usage (from the Austin_housing folder, env aus_housing_agent):
    python -m src.models.run_steps dev        # Step 2: baseline + dev comparison (a few minutes)
    python -m src.models.run_steps predict    # Step 6: back up the DB, then label all reviews (~35 min on the Mac)
    python -m src.models.run_steps test       # Step 5: final test evaluation; run ONCE, needs test gold + confirmation

Each command's output is shown and also saved to logs/run_steps_<step>.log.
"""
import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

from src import config
from src.labeling.common import GOLD_DIR, MODELS_DIR, PRED_DIR

ROOT = config.ROOT
LLM = "claude-haiku-5-5"
MODEL_DIR = MODELS_DIR / "review_classifier_v1"


def run(cmd: list[str], log) -> None:
    line = " ".join(cmd)
    print(f"\n>>> {line}", flush=True)
    log.write(f"\n>>> {line}\n")
    t = time.time()
    p = subprocess.Popen([sys.executable, "-m", *cmd], cwd=ROOT, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, bufsize=1)
    for out in p.stdout:
        sys.stdout.write(out)
        log.write(out)
    if p.wait() != 0:
        raise SystemExit(f"\nFAILED: {line}\nFull output in {log.name}")
    print(f"--- done in {time.time() - t:.0f}s", flush=True)


def need(path: Path, hint: str) -> None:
    if not path.exists():
        raise SystemExit(f"missing {path.relative_to(ROOT)}: {hint}")


def dev(log) -> None:
    need(MODEL_DIR / "heads.pt", "unzip the trained model into models/review_classifier_v1/")
    llm_dev = PRED_DIR / f"llm_{LLM}_dev_v1.2-p6.csv"
    need(llm_dev, "Haiku p6 dev predictions")
    run(["src.models.baseline"], log)
    run(["src.models.baseline", "--predict-gold", "dev"], log)
    run(["src.models.predict", "--gold-split", "dev"], log)
    run(["src.models.evaluate", "--split", "dev",
         f"baseline={PRED_DIR / 'baseline_dev.csv'}", f"llm={llm_dev}", f"deberta={PRED_DIR / 'deberta_dev.csv'}"], log)
    print("\nReport: docs/eval_dev.md")


def predict(log) -> None:
    need(MODEL_DIR / "heads.pt", "unzip the trained model into models/review_classifier_v1/")
    backup = config.DB_PATH.parent / "backups" / f"austin_housing_before_labels_{time.strftime('%Y%m%dT%H%M%S')}.db"
    backup.parent.mkdir(exist_ok=True)
    print(f"backing up the database -> {backup.relative_to(ROOT)}", flush=True)
    shutil.copy2(config.DB_PATH, backup)
    run(["src.models.predict", "--limit", "200", "--dry-run"], log)
    run(["src.models.predict"], log)


def test(log) -> None:
    need(MODEL_DIR / "heads.pt", "unzip the trained model into models/review_classifier_v1/")
    run(["src.labeling.load_gold"], log)
    gold = pd.read_csv(GOLD_DIR / "gold_v1_labels.csv", encoding="utf-8-sig")
    n = int((gold["split"] == "test").sum())
    if n < 400:
        raise SystemExit(f"only {n} of 400 test reviews are labeled in gold_v1_annotation.xlsx: finish the test gold first")
    if input("The test set is evaluated once. This also spends about $0.2 on Haiku. Type yes to go on: ").strip() != "yes":
        raise SystemExit("stopped")
    run(["src.labeling.llm_label", "--split", "test", "--max-cost", "0.5"], log)
    run(["src.models.baseline", "--predict-gold", "test"], log)
    run(["src.models.predict", "--gold-split", "test"], log)
    run(["src.models.evaluate", "--split", "test", "--final",
         f"baseline={PRED_DIR / 'baseline_test.csv'}", f"llm={PRED_DIR / f'llm_{LLM}_test.csv'}",
         f"deberta={PRED_DIR / 'deberta_test.csv'}"], log)
    print("\nReport: docs/eval_test.md; errors for analysis: data/processed/predictions/errors_deberta_test.csv")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["dev", "predict", "test"])
    step = ap.parse_args().step
    (ROOT / "logs").mkdir(exist_ok=True)
    with open(ROOT / "logs" / f"run_steps_{step}.log", "a", encoding="utf-8") as log:
        log.write(f"\n===== {step} {time.strftime('%F %T')} =====\n")
        {"dev": dev, "predict": predict, "test": test}[step](log)
