"""Inference for the review classifier (models/review_classifier_v*/).

Model folder: encoder/ (DeBERTa-v3 + tokenizer), heads.pt (type_head 768->4, topic_head 768->42 = 14 topics x
[none, pos, neg], topic-major), thresholds.json, config.json, metrics.json. v1 was trained elsewhere (format
reconstructed from its delivered predictions and verified against all 673,260 of them); v2+ come from
training/train_classifier.py, which writes the same format.

    input     config.input_format "{rating} stars | {property_name} | {text}", text cleaned with clean_text
    pooling   [CLS] token (last_hidden_state[:, 0]); probabilities = softmax per head / per topic
    type      argmax
    topic     with thresholds: neg if p_neg >= t_neg, else pos if p_pos >= t_pos, else none;
              topics without thresholds: argmax
    rules     generic -> every topic none; staff_shoutout -> only staff_management, which must be pos or neg
              (the larger of the two)
    chunking  (predict(..., chunk=True)) reviews longer than max_length tokens are split at sentence boundaries into
              pieces that fit, each with the same "{rating} stars | {property_name} | " header. Review type comes from
              the truncated full review; a topic is neg if any piece says neg, else pos if any piece says pos.
              Stored probabilities of a chunked review are those of the piece that decided the label.
"""
import json
import re
from pathlib import Path

import numpy as np

from src import config

MODEL_DIR = config.DB_PATH.parents[2] / "models" / "review_classifier_v1"
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


class ReviewClassifier:
    def __init__(self, model_dir: Path = MODEL_DIR, device: str | None = None):
        import torch
        from transformers import AutoModel, AutoTokenizer
        model_dir = Path(model_dir)
        self.torch = torch
        self.cfg = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        assert self.cfg.get("pooling", "cls") == "cls" and self.cfg.get("topic_layout", "topic_major") == "topic_major"
        self.thresholds = json.loads((model_dir / "thresholds.json").read_text(encoding="utf-8"))
        self.version = model_dir.name
        self.types, self.topics = self.cfg["review_types"], self.cfg["topics"]
        self.classes = self.cfg["topic_classes"]  # ["none", "pos", "neg"]
        self.max_length = self.cfg["max_length"]
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.tok = AutoTokenizer.from_pretrained(model_dir / "encoder")
        dtype = torch.float16 if self.device == "cuda" else torch.float32
        self.encoder = AutoModel.from_pretrained(model_dir / "encoder", dtype=dtype).to(self.device).eval()
        heads = torch.load(model_dir / "heads.pt", map_location=self.device, weights_only=True)
        self.heads = {k: {p: v.float() for p, v in h.items()} for k, h in heads.items()}

    def header(self, rating, property_name: str) -> str:
        return self.cfg["input_format"].split("{text}")[0].format(rating=int(rating), property_name=property_name or "")

    def format(self, rating, property_name: str, text: str) -> str:
        from src.analysis.text import clean_text
        return self.cfg["input_format"].format(rating=int(rating), property_name=property_name or "",
                                               text=clean_text(text))

    def chunks(self, rating, property_name: str, text: str) -> list[str]:
        """Pieces of a review that each fit in max_length tokens (one piece if the review already fits)."""
        from src.analysis.text import clean_text
        text, head = clean_text(text), self.header(rating, property_name)
        if len(self.tok(head + text)["input_ids"]) <= self.max_length:
            return [head + text]
        budget = self.max_length - len(self.tok(head)["input_ids"]) - 2
        pieces, cur, cur_n = [], [], 0
        for s in (s for s in SENTENCE.split(text) if s.strip()):
            n = len(self.tok(s, add_special_tokens=False)["input_ids"]) + 1
            if cur and cur_n + n > budget:
                pieces.append(" ".join(cur))
                cur, cur_n = [], 0
            cur.append(s)  # a single sentence longer than the budget is truncated by the tokenizer
            cur_n += n
        if cur:
            pieces.append(" ".join(cur))
        return [head + p for p in pieces]

    def probabilities(self, inputs: list[str], batch_size: int = 64) -> tuple[np.ndarray, np.ndarray]:
        """Returns type probabilities [n, 4] and topic probabilities [n, 14, 3]."""
        torch = self.torch
        order = np.argsort([len(s) for s in inputs])  # length-sorted batches pad less
        type_p = np.zeros((len(inputs), len(self.types)), dtype=np.float32)
        topic_p = np.zeros((len(inputs), len(self.topics), len(self.classes)), dtype=np.float32)
        with torch.no_grad():
            for start in range(0, len(inputs), batch_size):
                idx = order[start:start + batch_size]
                batch = self.tok([inputs[i] for i in idx], truncation=True, max_length=self.max_length,
                                 padding=True, return_tensors="pt").to(self.device)
                cls = self.encoder(**batch).last_hidden_state[:, 0].float()
                t = torch.softmax(cls @ self.heads["type_head"]["weight"].T + self.heads["type_head"]["bias"], -1)
                logits = cls @ self.heads["topic_head"]["weight"].T + self.heads["topic_head"]["bias"]
                p = torch.softmax(logits.view(len(idx), len(self.topics), len(self.classes)), -1)
                type_p[idx], topic_p[idx] = t.cpu().numpy(), p.cpu().numpy()
        return type_p, topic_p

    def topic_labels(self, topic_p: np.ndarray) -> list[list[str]]:
        """Thresholded topic labels, before the review-type rules."""
        labels = []
        for r in range(len(topic_p)):
            row = []
            for j, topic in enumerate(self.topics):
                p_none, p_pos, p_neg = topic_p[r, j]
                th = self.thresholds.get(topic)
                if th:
                    row.append("neg" if p_neg >= th["neg"] else "pos" if p_pos >= th["pos"] else "none")
                else:
                    row.append(self.classes[int(topic_p[r, j].argmax())])
            labels.append(row)
        return labels

    def apply_rules(self, types: list[str], labels: list[list[str]], topic_p: np.ndarray) -> list[list[str]]:
        sm = self.topics.index("staff_management")
        out = []
        for r, (review_type, row) in enumerate(zip(types, labels)):
            row = list(row)
            if review_type in ("generic", "staff_shoutout"):
                row = [lab if (j == sm and review_type == "staff_shoutout") else "none" for j, lab in enumerate(row)]
                if review_type == "staff_shoutout" and row[sm] == "none":
                    row[sm] = "pos" if topic_p[r, sm, 1] >= topic_p[r, sm, 2] else "neg"
            out.append(row)
        return out

    def decide(self, type_p: np.ndarray, topic_p: np.ndarray) -> tuple[list[str], list[list[str]]]:
        types = [self.types[i] for i in type_p.argmax(1)]
        return types, self.apply_rules(types, self.topic_labels(topic_p), topic_p)

    def predict(self, rows: list[tuple], batch_size: int = 64, chunk: bool = True):
        """rows: (rating, property_name, text). Returns types, labels, type_p [n, 4], topic_p [n, 14, 3]."""
        full = [self.format(*r) for r in rows]
        type_p, topic_p = self.probabilities(full, batch_size)
        if not chunk:
            types, labels = self.decide(type_p, topic_p)
            return types, labels, type_p, topic_p
        types = [self.types[i] for i in type_p.argmax(1)]
        labels = self.topic_labels(topic_p)
        pieces, owner = [], []
        for i, r in enumerate(rows):
            parts = self.chunks(*r)
            if len(parts) > 1:
                pieces += parts
                owner += [i] * len(parts)
        if pieces:
            piece_p = self.probabilities(pieces, batch_size)[1]
            piece_lab = self.topic_labels(piece_p)
            owner = np.array(owner)
            for i in np.unique(owner):
                idx = np.where(owner == i)[0]
                for j in range(len(self.topics)):
                    labs = [piece_lab[q][j] for q in idx]
                    label = "neg" if "neg" in labs else "pos" if "pos" in labs else "none"
                    col = {"neg": 2, "pos": 1, "none": 0}[label]
                    best = idx[np.argmax(piece_p[idx, j, col])] if label != "none" else idx[
                        np.argmax(piece_p[idx, j, 0])]
                    labels[i][j] = label
                    topic_p[i, j] = piece_p[best, j]
        return types, self.apply_rules(types, labels, topic_p), type_p, topic_p
