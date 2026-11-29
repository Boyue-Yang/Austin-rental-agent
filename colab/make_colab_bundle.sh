#!/usr/bin/env bash
# Pack what Colab needs to train DeBERTa into one zip: colab/austin_colab_bundle.zip
# Run from anywhere:  bash colab/make_colab_bundle.sh
# Add --fake-only to pack without llm_train_v1.jsonl (pipeline smoke test only).
# Never packs .env, the database, raw data, or models.
set -euo pipefail
cd "$(dirname "$0")/.."            # project root (Austin_housing)
OUT=colab/austin_colab_bundle.zip
DATA=data/processed/labels/llm_train_v1.jsonl
POOL=data/processed/labels/train_pool_v1.csv

files=(requirements.txt "$POOL")
if [[ "${1:-}" != "--fake-only" ]]; then
  if [[ ! -s "$DATA" ]]; then
    echo "Missing $DATA (LLM labeling not finished?). Use --fake-only for a smoke-test bundle." >&2
    exit 1
  fi
  files+=("$DATA")
fi

rm -f "$OUT"
zip -qr "$OUT" src "${files[@]}" -x '*__pycache__*' '*.pyc' '*.DS_Store' '.env' '*/.env'
if unzip -l "$OUT" | grep -qE '(^|/)\.env$'; then echo ".env ended up in the zip, aborting" >&2; rm -f "$OUT"; exit 1; fi
echo "Wrote $OUT ($(du -h "$OUT" | cut -f1))"
unzip -l "$OUT" | grep -E 'labels/|requirements' || true
echo "Next: drag it into Google Drive -> My Drive/austin_rental/"
