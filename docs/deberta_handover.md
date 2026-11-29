# DeBERTa pipeline: handover (2026-11-29)

All six steps of `docs/labeling_and_training.md` are done. Every review now has a type and 14 topic labels in the
database, and the model meets both targets on the 400 test reviews.

| | review type accuracy | mean topic macro F1 |
|---|---|---|
| Target | ≥ 0.85 | ≥ 0.75 |
| **DeBERTa (test, 400)** | **0.902** (weighted 0.858) | **0.769** (weighted 0.802) |
| Haiku p6, the teacher (test) | 0.910 | 0.896 |
| TF-IDF + LR baseline (test) | 0.820 | 0.623 |

Full numbers: `docs/eval_test.md` (test) and `docs/eval_dev.md` (dev). Error analysis: `docs/error_analysis_test.md`.

## Where things are

Code and reports are on GitHub, branch `deberta-pipeline`. Data and models are **not** in git; they are in the
shared Google Drive folder `austin_rental/`:

| What | Where |
|---|---|
| Trained model `review_classifier_v1` (encoder, heads, thresholds, config, metrics) | Drive `review_classifier_v1.zip` → unzip into `models/` |
| Data bundle (labels, gold, predictions, LLM cache, baseline, updated database) | Drive `deberta_handover_data.zip` → unzip in the project root |
| Error analysis with review text excerpts | inside the data bundle, `handover/error_analysis_test_with_text.md` |

The data bundle keeps the project paths, so unzipping it in `Austin_housing/` puts every file where the code expects it:

- `data/processed/austin_housing.db`: the database with the new `review_labels` (48,090 rows) and `review_topics`
  (673,260 rows) tables and the `property_topic_summary` view, `model_version = review_classifier_v1`.
- `data/processed/labels/`: `train_pool_v1.csv` (14,863 reviews, property-level split train 13,378 / val 1,485) and
  `llm_train_v1.jsonl` (Haiku labels for all of them, 0 rule violations).
- `data/processed/gold/`: `gold_v1_annotation.xlsx` with all 500 gold labels (dev G0001–G0100, test G0101–G0500),
  `gold_v1_labels.csv` (validated by `load_gold`: 0 problems), and the reviewer's original test workbook.
- `data/processed/predictions/`: dev and test predictions of all three systems and the error lists.
- `data/raw/llm_labels/`: cached Claude responses. Reruns of `llm_label.py` on cached reviews are free.
- `models/baseline_v1/`: the TF-IDF baseline.

## What was done

1. **Gold labels.** Guideline v1.2 (14 topics, new `unit_facilities`). Dev labeled by hand. Test was pre-labeled by an
   LLM, then every row was reviewed by a person (59 rows changed); 7 rule violations and 6 guideline conflicts
   were fixed before the test run.
2. **LLM labels.** Prompt p6 (guideline sections 3–6). Haiku chosen over Sonnet after the dev comparison
   (`docs/llm_dev_comparison_v1.2-p6.md`). 14,863 reviews for about $5.
3. **Training.** Settings exactly as in the spec (deberta-v3-base, 256 tokens, bf16, batch 16, lr 2e-5, 4 epochs,
   seed 42). Trained on Google Colab (L4, 17 minutes). Validation: type 0.928, topic F1 0.810 (0.829 after
   per-topic thresholds, optimistic because tuned on the same split). The Mac (Apple MPS) also works, about 3.5 hours.
4. **Prediction.** All 48,090 English Google reviews on the Mac in 21 minutes:
   lived_experience 30,653, staff_shoutout 9,039, prospective 6,682, generic 1,716.
5. **Test evaluation.** Run once, at the end, for all three systems.

## How to rerun

```
conda activate aus_housing_agent
python -m src.models.run_steps dev       # baseline + dev comparison
python -m src.models.run_steps predict   # back up the DB, label all reviews
python -m src.models.run_steps test      # final test evaluation (asks for confirmation; ~$0.2 of Haiku)
```

Training on Colab: `colab/README.md` (bundle script + notebook). On the Mac:
`caffeinate -i python -m src.models.train_classifier`.

## Code changes worth knowing

- `src/labeling/common.py`: `load_jsonl` now splits on `"\n"`, not `splitlines()`. Some reviews contain
  characters such as U+2028 that `splitlines()` treats as line breaks, which broke the JSON parsing.
- `src/models/run_steps.py`: one command per step, stops at the first failure, logs to `logs/`.
- `colab/`: bundle script and notebook for Colab training (the bundle never includes `.env`).

## Known limits (for the report)

- DeBERTa learns Haiku's labels, so Haiku's mistakes carry over (34% of DeBERTa's test errors are shared with Haiku).
- 17 of 39 type errors are tour-praise reviews: the guideline example says `staff_shoutout`, the test gold says
  `prospective`. The gold was not changed after seeing test results. The rule should be settled for a next version.
- Reviews longer than 256 tokens (16%) are cut. Long reviews have 3.5 topic errors each versus 0.6 for the rest.
- The model over-labels angry 1★ reviews (253 extra topics vs 117 missed on test).
- The test gold started from LLM pre-labels, so LLM and DeBERTa test scores may be slightly optimistic.
- Small classes (`location = neg` 5 examples, `elevators_access = pos` 3, `parking = pos` 4) give unstable F1.

## Suggested next steps

1. Use `review_labels` / `review_topics` / `property_topic_summary` in the agent tools.
2. If time allows: max length 512 or chunking for long reviews, and a fixed tour-praise rule.
