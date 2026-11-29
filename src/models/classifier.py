"""Multi-task DeBERTa review classifier: one shared encoder, a 4-way review type head and one three-way head per topic (14 in schema v1.2).

Also holds the decoding rules (thresholds + type constraints) so training, prediction and evaluation agree.
"""
import contextlib
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn
from transformers import AutoModel, AutoTokenizer

from src.labeling.schema import LABEL_SCHEMA_VERSION, REVIEW_TYPES, TOPIC_CLASSES, TOPICS


def pick_device(name: str = "auto") -> torch.device:
    if name != "auto":
        return torch.device(name)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def autocast(device: torch.device, dtype):
    """Mixed precision context; a no-op for fp32 (an inactive torch.autocast still trips MPS kernels)."""
    return torch.autocast(device.type, dtype=dtype) if dtype is not None else contextlib.nullcontext()


class ReviewClassifier(nn.Module):
    def __init__(self, encoder_name: str, dropout: float = 0.1):
        super().__init__()
        # transformers >= 5 keeps the checkpoint dtype (fp16 for deberta-v3-base) unless told otherwise;
        # train and keep master weights in fp32, mixed precision only via autocast.
        self.encoder = AutoModel.from_pretrained(encoder_name, dtype=torch.float32)
        hidden = self.encoder.config.hidden_size
        self.dropout = nn.Dropout(dropout)
        self.type_head = nn.Linear(hidden, len(REVIEW_TYPES))
        # One independent Linear(hidden -> 3) head per topic, stored as one matrix.
        self.topic_head = nn.Linear(hidden, len(TOPICS) * len(TOPIC_CLASSES))

    def forward(self, input_ids, attention_mask):
        h = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state[:, 0]
        h = self.dropout(h)
        return self.type_head(h), self.topic_head(h).view(-1, len(TOPICS), len(TOPIC_CLASSES))

    def save(self, out_dir: Path, tokenizer, meta: dict) -> None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        self.encoder.save_pretrained(out_dir / "encoder")
        tokenizer.save_pretrained(out_dir / "encoder")
        torch.save({"type_head": self.type_head.state_dict(), "topic_head": self.topic_head.state_dict()},
                   out_dir / "heads.pt")
        (out_dir / "config.json").write_text(json.dumps(meta, indent=2))


def load(model_dir: Path, device: torch.device):
    model_dir = Path(model_dir)
    meta = json.loads((model_dir / "config.json").read_text())
    if (list(meta["topics"]) != list(TOPICS) or list(meta["review_types"]) != list(REVIEW_TYPES)
            or meta.get("label_schema_version") != LABEL_SCHEMA_VERSION):
        raise SystemExit(f"model was trained with label schema {meta.get('label_schema_version')}, "
                         f"src/labeling/schema.py is {LABEL_SCHEMA_VERSION}")
    model = ReviewClassifier(str(model_dir / "encoder"))
    heads = torch.load(model_dir / "heads.pt", map_location="cpu")
    model.type_head.load_state_dict(heads["type_head"])
    model.topic_head.load_state_dict(heads["topic_head"])
    tok = AutoTokenizer.from_pretrained(model_dir / "encoder")
    thr_path = model_dir / "thresholds.json"
    thresholds = json.loads(thr_path.read_text()) if thr_path.exists() else {}
    return model.to(device).eval(), tok, meta, thresholds


@torch.no_grad()
def predict_proba(model, tok, texts: list[str], device, max_length: int = 256, batch_size: int = 32,
                  autocast_dtype=None):
    """-> (type probs [n, 4], topic probs [n, n_topics, 3]) as numpy arrays."""
    model.eval()
    type_p, topic_p = [], []
    for i in range(0, len(texts), batch_size):
        enc = tok(texts[i:i + batch_size], truncation=True, max_length=max_length, padding=True, return_tensors="pt")
        enc = {k: v.to(device) for k, v in enc.items() if k in ("input_ids", "attention_mask")}
        with autocast(device, autocast_dtype):
            lt, lp = model(**enc)
        type_p.append(torch.softmax(lt.float(), -1).cpu().numpy())
        topic_p.append(torch.softmax(lp.float(), -1).cpu().numpy())
    return np.concatenate(type_p), np.concatenate(topic_p)


def decode_topic(p: np.ndarray, thr: dict | None) -> np.ndarray:
    """p: [n, 3] (none, pos, neg) -> class names. thr {"pos": t, "neg": t} or None for argmax.
    With thresholds: neg if p(neg) >= t_neg, else pos if p(pos) >= t_pos, else none."""
    if not thr:
        return np.array(TOPIC_CLASSES)[p.argmax(1)]
    out = np.full(len(p), "none", dtype=object)
    out[p[:, 1] >= thr["pos"]] = "pos"
    out[p[:, 2] >= thr["neg"]] = "neg"
    return out


def decode(type_p: np.ndarray, topic_p: np.ndarray, thresholds: dict, constrain: bool = True) -> dict:
    """-> {"review_type": array, topic: array} with the type constraints of the schema applied."""
    types = np.array(REVIEW_TYPES)[type_p.argmax(1)]
    out = {"review_type": types}
    for j, t in enumerate(TOPICS):
        out[t] = decode_topic(topic_p[:, j], thresholds.get(t))
    if constrain:
        apply_constraints(out, topic_p)
    return out


def apply_constraints(out: dict, topic_p: np.ndarray) -> None:
    """generic -> no topics; staff_shoutout -> only staff_management, which must be pos or neg."""
    types = out["review_type"]
    staff = TOPICS.index("staff_management")
    for t in TOPICS:
        out[t] = np.where(types == "generic", "none", out[t])
        if t != "staff_management":
            out[t] = np.where(types == "staff_shoutout", "none", out[t])
    need = (types == "staff_shoutout") & (out["staff_management"] == "none")
    pick = np.where(topic_p[:, staff, 1] >= topic_p[:, staff, 2], "pos", "neg")
    out["staff_management"] = np.where(need, pick, out["staff_management"])
