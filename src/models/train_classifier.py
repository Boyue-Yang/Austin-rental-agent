"""Train the multi-task DeBERTa review classifier on LLM labels (Step 4 of docs/labeling_and_training.md).

Usage:
    python -m src.models.train_classifier                                  # data/processed/labels/llm_train_v1.jsonl
    python -m src.models.train_classifier --fake 400 --epochs 1 --out models/smoke   # pipeline test, random labels

Loss: cross-entropy of the type head + sum of the topic cross-entropies (one per topic in schema.TOPICS), each topic weighted by
inverse square root class frequency in the training split. Validates on the `val` split (property-level)
every epoch and keeps the checkpoint with the best mean topic macro F1. Afterwards tunes per-topic
pos / neg thresholds on `val` where they beat argmax.

Output (models/ is not committed): <out>/encoder/ (weights + tokenizer), heads.pt, config.json,
thresholds.json, metrics.json.
"""
import argparse
import json
import math
import random
import time

import numpy as np
import pandas as pd
import torch
from torch import nn
from transformers import AutoTokenizer, get_linear_schedule_with_warmup

from src.labeling.common import LABELS_DIR, MODELS_DIR, load_jsonl, model_input
from src.labeling.schema import LABEL_SCHEMA_VERSION, REVIEW_TYPES, TOPIC_CLASSES, TOPICS
from src.models.classifier import ReviewClassifier, autocast, decode, decode_topic, pick_device, predict_proba
from src.models.metrics import score, topic_scores

DTYPES = {"fp32": None, "bf16": torch.bfloat16, "fp16": torch.float16}


def fake_data(n: int, seed: int) -> pd.DataFrame:
    """n rows of the real train pool with random labels (about 2 topics per review), for testing the pipeline."""
    rng = np.random.default_rng(seed)
    pool = pd.read_csv(LABELS_DIR / "train_pool_v1.csv", encoding="utf-8-sig", dtype={"review_id": str})
    df = pool.sample(n=n, random_state=seed).reset_index(drop=True)
    df["split"] = np.where(np.arange(n) < int(n * 0.8), "train", "val")
    df["review_type"] = rng.choice(REVIEW_TYPES, size=n)
    for t in TOPICS:
        df[t] = rng.choice(TOPIC_CLASSES, size=n, p=[0.85, 0.08, 0.07])
    return df


def encode_labels(df: pd.DataFrame):
    y_type = df["review_type"].map(REVIEW_TYPES.index).to_numpy()
    y_topic = np.stack([df[t].map(TOPIC_CLASSES.index).to_numpy() for t in TOPICS], axis=1)
    return y_type, y_topic


def class_weights(y_topic: np.ndarray) -> torch.Tensor:
    """[n_topics, 3]: (n / n_c) ** 0.5, normalized so the average weight per training example is 1."""
    w = np.ones((len(TOPICS), len(TOPIC_CLASSES)))
    for j in range(len(TOPICS)):
        counts = np.bincount(y_topic[:, j], minlength=len(TOPIC_CLASSES)).astype(float)
        present = counts > 0
        w[j, present] = np.sqrt(counts.sum() / counts[present])
        w[j] /= (w[j] * counts).sum() / counts.sum()
    return torch.tensor(w, dtype=torch.float32)


def evaluate(model, tok, df, device, args, thresholds=None):
    type_p, topic_p = predict_proba(model, tok, df["input"].tolist(), device, args.max_length,
                                    args.batch_size * 2, DTYPES[args.precision])
    pred = pd.DataFrame(decode(type_p, topic_p, thresholds or {}, constrain=True))
    return score(df.reset_index(drop=True), pred), type_p, topic_p


def tune_thresholds(val: pd.DataFrame, topic_p: np.ndarray) -> dict:
    """Per topic: best (t_pos, t_neg) on val by macro F1, kept only if it beats argmax."""
    grid = np.round(np.arange(0.1, 0.91, 0.05), 2)
    out = {}
    for j, t in enumerate(TOPICS):
        y = val[t].to_numpy()
        base = topic_scores(y, decode_topic(topic_p[:, j], None))["macro_f1"]
        best, best_thr = base, None
        for tp in grid:
            for tn in grid:
                f = topic_scores(y, decode_topic(topic_p[:, j], {"pos": tp, "neg": tn}))["macro_f1"]
                if f > best + 1e-9:
                    best, best_thr = f, {"pos": float(tp), "neg": float(tn)}
        if best_thr and not math.isnan(base):
            out[t] = best_thr
    return out


def main(args) -> None:
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = pick_device(args.device)
    df = fake_data(args.fake, args.seed) if args.fake else load_jsonl(args.data)
    df["input"] = [model_input(r, p, t) for r, p, t in zip(df["rating"], df["property_name"], df["text"])]
    train, val = df[df["split"] == "train"].reset_index(drop=True), df[df["split"] == "val"].reset_index(drop=True)
    print(f"device {device}, precision {args.precision}; {len(train)} train / {len(val)} val"
          + (" (FAKE random labels)" if args.fake else ""), flush=True)

    tok = AutoTokenizer.from_pretrained(args.encoder)
    model = ReviewClassifier(args.encoder).to(device)
    y_type, y_topic = encode_labels(train)
    cw = class_weights(y_topic).to(device)
    enc = tok(train["input"].tolist(), truncation=True, max_length=args.max_length)
    lengths = np.array([len(x) for x in enc["input_ids"]])
    print(f"tokens per review: median {np.median(lengths):.0f}, "
          f"{(lengths >= args.max_length).mean():.1%} truncated at {args.max_length}", flush=True)

    steps_per_epoch = math.ceil(len(train) / (args.batch_size * args.grad_accum))
    total = steps_per_epoch * args.epochs if not args.max_steps else min(args.max_steps, steps_per_epoch * args.epochs)
    no_decay = ("bias", "LayerNorm.weight", "layernorm", "norm.weight")
    groups = [
        {"params": [p for n, p in model.named_parameters() if not any(k in n for k in no_decay)], "weight_decay": args.wd},
        {"params": [p for n, p in model.named_parameters() if any(k in n for k in no_decay)], "weight_decay": 0.0},
    ]
    opt = torch.optim.AdamW(groups, lr=args.lr)
    sched = get_linear_schedule_with_warmup(opt, int(total * args.warmup), total)
    ce_type = nn.CrossEntropyLoss()
    amp = DTYPES[args.precision]
    scaler = torch.amp.GradScaler(device.type, enabled=args.precision == "fp16")

    def batch(idx):
        b = tok.pad({"input_ids": [enc["input_ids"][i] for i in idx],
                     "attention_mask": [enc["attention_mask"][i] for i in idx]}, return_tensors="pt")
        return (b["input_ids"].to(device), b["attention_mask"].to(device),
                torch.tensor(y_type[idx], device=device), torch.tensor(y_topic[idx], device=device))

    best, history, step, t_start = -1.0, [], 0, time.time()
    out_dir = args.out
    meta = {"encoder": args.encoder, "label_schema_version": LABEL_SCHEMA_VERSION, "review_types": REVIEW_TYPES, "topics": TOPICS, "topic_classes": TOPIC_CLASSES,
            "input_format": "{rating} stars | {property_name} | {text}", "max_length": args.max_length,
            "train_data": "FAKE" if args.fake else str(args.data), "n_train": len(train), "n_val": len(val),
            "args": {k: str(v) for k, v in vars(args).items()}}
    for epoch in range(args.epochs):
        model.train()
        order = np.random.permutation(len(train))
        t_epoch, running = time.time(), []
        for k in range(0, len(order), args.batch_size):
            ids, mask, yt, yp = batch(order[k:k + args.batch_size])
            with autocast(device, amp):
                lt, lp = model(ids, mask)
            loss = ce_type(lt.float(), yt)
            lp = lp.float()
            for j in range(len(TOPICS)):
                loss = loss + nn.functional.cross_entropy(lp[:, j], yp[:, j], weight=cw[j])
            scaler.scale(loss / args.grad_accum).backward()
            running.append(loss.item())
            if (k // args.batch_size + 1) % args.grad_accum == 0 or k + args.batch_size >= len(order):
                scaler.unscale_(opt)
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                scaler.step(opt)
                scaler.update()
                opt.zero_grad(set_to_none=True)
                sched.step()
                step += 1
                if step % args.log_every == 0:
                    el = time.time() - t_epoch
                    print(f"epoch {epoch + 1} step {step}/{total} loss {np.mean(running[-50:]):.3f} "
                          f"{el / (k + args.batch_size) * args.batch_size:.2f}s per batch of {args.batch_size}",
                          flush=True)
                if args.max_steps and step >= args.max_steps:
                    break
        train_s = time.time() - t_epoch
        res, _, topic_p = evaluate(model, tok, val, device, args)
        history.append({"epoch": epoch + 1, "train_seconds": round(train_s), "train_loss": float(np.mean(running)),
                        "val_type_acc": res["type_acc"], "val_mean_topic_macro_f1": res["mean_topic_macro_f1"]})
        print(json.dumps(history[-1]), flush=True)
        if res["mean_topic_macro_f1"] > best:
            best = res["mean_topic_macro_f1"]
            model.save(out_dir, tok, {**meta, "best_epoch": epoch + 1})
        if args.max_steps and step >= args.max_steps:
            break

    # Reload the best checkpoint's heads/encoder is implicit: tune thresholds with the saved model.
    from src.models.classifier import load
    model, tok, _, _ = load(out_dir, device)
    res_argmax, _, topic_p = evaluate(model, tok, val, device, args)
    thresholds = tune_thresholds(val, topic_p)
    res_thr, _, _ = evaluate(model, tok, val, device, args, thresholds)
    (out_dir / "thresholds.json").write_text(json.dumps(thresholds, indent=2))
    (out_dir / "metrics.json").write_text(json.dumps(
        {"history": history, "val_argmax": res_argmax, "val_thresholds": res_thr}, indent=2))
    print(f"val mean topic macro F1: argmax {res_argmax['mean_topic_macro_f1']:.3f}, "
          f"with thresholds {res_thr['mean_topic_macro_f1']:.3f} ({len(thresholds)} topics tuned; "
          f"optimistic: tuned on the same split)")
    print(f"total {time.time() - t_start:.0f}s -> {out_dir}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=lambda s: __import__("pathlib").Path(s), default=LABELS_DIR / "llm_train_v1.jsonl")
    ap.add_argument("--fake", type=int, default=0, help="use N pool reviews with random labels (pipeline test)")
    ap.add_argument("--out", type=lambda s: __import__("pathlib").Path(s), default=MODELS_DIR / "review_classifier_v1")
    ap.add_argument("--encoder", default="microsoft/deberta-v3-base")
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--max-steps", type=int, default=0)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--grad-accum", type=int, default=1)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--wd", type=float, default=0.01)
    ap.add_argument("--warmup", type=float, default=0.06)
    ap.add_argument("--max-length", type=int, default=256)
    ap.add_argument("--precision", choices=DTYPES, default="bf16")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--log-every", type=int, default=5)
    main(ap.parse_args())
