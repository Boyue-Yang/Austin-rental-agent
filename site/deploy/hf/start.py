"""Space entry point: fetch the private data once, then run the API on port 7860."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "processed"
NEED = [DATA / "austin_housing.db", DATA / "index" / "review_index.db", DATA / "index" / "embeddings.npy"]

if not all(p.exists() for p in NEED):
    from huggingface_hub import snapshot_download
    repo = os.environ["DATA_REPO"]  # e.g. your-name/austin-rental-data (private dataset)
    print(f"Downloading data from {repo} ...", flush=True)
    snapshot_download(repo_id=repo, repo_type="dataset", local_dir=str(DATA), token=os.getenv("HF_TOKEN"))

sys.exit(subprocess.call([sys.executable, "site/server.py", "--host", "0.0.0.0", "--port", "7860"], cwd=HERE))
