# Review classifier training (v2)

Train on Google Colab (or locally), run inference and evaluation locally.

## Files

| File | Purpose |
|---|---|
| `train_classifier.py` | Training script. Self-contained (no project imports), so it runs on Colab as is |
| `train_colab.ipynb` | Colab notebook; run the cells in order |
| `data/train_v2.jsonl` | Training data (git-ignored), built by `python -m src.models.prepare_training_data` |
| `colab_package.zip` | Upload package (git-ignored): the script plus the data, about 4.6 MB |

Training data is the same as for v1: 14,863 English Google Maps reviews labeled by Claude Haiku with annotation
guideline v1.2; train/val split by property, 13,378 / 1,485 reviews.

## Model

- `microsoft/deberta-v3-base`, [CLS] vector, a review-type head (4 classes) and a topic head (14 topics x
  none / pos / neg).
- Loss: cross-entropy of the type head plus the sum of the 14 topic cross-entropies, each topic with class weights
  equal to the inverse square root of class frequency (most topics are `none` for most reviews; without weights
  the model learns to predict `none` everywhere).
- Weights are loaded in fp32 and mixed precision is used only through autocast: the hub checkpoint is stored in
  fp16, and AdamW on fp16 weights produces NaN.

## Differences from v1

- `max_length` 512 instead of 256. About 1.4% of all reviews are longer than 512 tokens; at inference they are
  split into sentence chunks (`ReviewClassifier.predict(chunk=True)`).
- No model selection on the validation split: the last epoch is kept. Validation is used only for thresholds and
  reporting.
- Reported validation scores are cross-fitted: the validation properties are split in two halves, thresholds are
  tuned on one half and scored on the other.
- `val_probabilities.npz` is saved so that local inference can be checked against training.

## Results (v1 -> v2)

| Set | Topic macro F1 (pos/neg) | Long reviews (>256 tokens) |
|---|---|---|
| Validation, argmax | 0.807 -> 0.833 | |
| Human test set (400) | 0.770 -> 0.800 | 0.621 -> 0.708 |
| GPT audit, validation reviews (101) | 0.796 -> 0.833 (with chunking) | 0.674 -> 0.783 |

Review-type accuracy on the test set is 0.902 (v1) and 0.897 (v2), a difference of two reviews.

## Steps

1. Locally: `python -m src.models.prepare_training_data` (rerun when the data changes; it rebuilds the zip).
2. Upload `training/colab_package.zip` to Google Drive, folder `MyDrive/austin_rental/`.
3. Open `train_colab.ipynb` in VS Code, select a Colab kernel with a GPU, and run the cells in order. Run the smoke
   test (cell 6) before the full training run (cell 7).
4. Download `review_classifier_v2.zip` from Drive and unzip it into `models/` (giving `models/review_classifier_v2/`).
5. Check and evaluate locally (scores with chunking on and off):
   `python -m src.models.evaluate_classifier models/review_classifier_v1 models/review_classifier_v2 --check`
6. Label the reviews: `python -m src.models.label_reviews --model-dir models/review_classifier_v2`

Training time for 4 epochs: about 6 minutes on an A100, about 1 hour on a T4.

Local training on an 8 GB GPU (RTX 4060) also works: batch 8 with gradient accumulation 2 and gradient
checkpointing uses about 3.5 GB of memory, about 1 hour for 4 epochs:

```
pip install sentencepiece protobuf
python train_classifier.py --data data/train_v2.jsonl --out ../models/review_classifier_v2 \
    --batch-size 8 --grad-accum 2 --grad-checkpointing
```
