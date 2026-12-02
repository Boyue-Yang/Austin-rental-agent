#!/usr/bin/env bash
# Build the Hugging Face Space folder and upload the private data.
#   bash site/deploy/make_space.sh <hf-username>
# Run from the Austin_housing folder after `huggingface-cli login` (a token with write access).
set -euo pipefail
USER_NAME="${1:?usage: make_space.sh <hf-username>}"
SPACE="$USER_NAME/austin-rental-insight"
DATA_REPO="$USER_NAME/austin-rental-data"
OUT="$(mktemp -d)/space"
mkdir -p "$OUT/site"

# code only: the agent and what it imports
rsync -a --exclude __pycache__ --exclude collectors --exclude labeling --exclude models src "$OUT/"
cp site/server.py "$OUT/site/"
cp site/deploy/hf/Dockerfile site/deploy/hf/start.py site/deploy/hf/README.md "$OUT/"

# 1) private dataset with the database and the review index (about 1 GB)
huggingface-cli repo create "$DATA_REPO" --repo-type dataset --private -y || true
huggingface-cli upload "$DATA_REPO" data/processed/austin_housing.db austin_housing.db --repo-type dataset
huggingface-cli upload "$DATA_REPO" data/processed/index index --repo-type dataset

# 2) the Space itself (code only)
huggingface-cli repo create "$SPACE" --repo-type space --space_sdk docker -y || true
huggingface-cli upload "$SPACE" "$OUT" . --repo-type space
echo "Done. Now set the Space secrets/variables listed in its README: https://huggingface.co/spaces/$SPACE/settings"
