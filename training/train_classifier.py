"""Train the review classifier (DeBERTa-v3 + review-type head + 14 topic heads). Self-contained: runs on Colab.

    python train_classifier.py --data data/train_v2.jsonl --out out/review_classifier_v2

Input: one JSON object per line with review_id, place_id, split (train/val), rating, property_name, text (already
cleaned), review_type, topics {topic: none/pos/neg}. Train/val are split by property (no property in both).

Output folder (the format src/models/review_classifier.py loads):
    encoder/          DeBERTa encoder + tokenizer (save_pretrained)
    heads.pt          {"type_head": {weight [4,768], bias}, "topic_head": {weight [42,768], bias}}
                      topic_head is topic-major: logits.view(n, 14, 3), classes [none, pos, neg]
    thresholds.json   per topic {"neg": t, "pos": t}: neg if p_neg >= t_neg, else pos if p_pos >= t_pos, else none.
                      Topics with too few validation examples are left out and use argmax.
    config.json       input format, max_length, pooling, labels, training arguments
    metrics.json      validation metrics per epoch; final metrics with thresholds cross-fitted on two halves of the
                      validation properties (the reported numbers never use thresholds tuned on the same reviews)

Model: [CLS] of the last hidden state -> dropout -> linear heads. Loss = CE(type) + sum over the 14 topics of a
class-weighted CE (weights: inverse sqrt of class frequency), as in docs/labeling_and_training.md.
Consistency rules (applied at decision time, also in metrics): generic -> all topics none; staff_shoutout -> only
staff_management, forced to pos or neg.
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn
from transformers import AutoModel, AutoTokenizer, get_linear_schedule_with_warmup

TYPES = ["lived_experience", "prospective", "staff_shoutout", "generic"]
TOPICS = ["maintenance_repairs", "unit_facilities", "elevators_access", "pests_mold", "noise", "cleanliness",
          "safety_security", "parking", "staff_management", "leasing_process", "fees_deposit", "amenities",
          "unit_building", "location"]
CLASSES = ["none", "pos", "neg"]
INPUT_FORMAT = "{rating} stars | {property_name} | {text}"
GRID = np.round(np.arange(0.05, 0.951, 0.025), 3)
MIN_SUPPORT = 8  # validation examples of a class needed to tune its threshold


class Classifier(nn.Module):
    def __init__(self, encoder_name: str, dropout: float):
        super().__init__()
        # fp32 master weights: the hub checkpoint of deberta-v3-base is stored in fp16 and recent transformers keep
        # the stored dtype; AdamW on fp16 weights gives NaN. Mixed precision is applied by autocast only.
        self.encoder = AutoModel.from_pretrained(encoder_name, dtype=torch.float32)
        h = self.encoder.config.hidden_size
        self.dropout = nn.Dropout(dropout)
        self.type_head = nn.Linear(h, len(TYPES))
        self.topic_head = nn.Linear(h, len(TOPICS) * len(CLASSES))

    def forward(self, input_ids, attention_mask, token_type_ids=None):
        out = self.encoder(input_ids=input_ids, attention_mask=attention_mask, token_type_ids=token_type_ids)
        cls = self.dropout(out.last_hidden_state[:, 0])
        return self.type_head(cls), self.topic_head(cls).view(-1, len(TOPICS), len(CLASSES))


def load(path: str) -> list[dict]:
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    for r in rows:
        r["input"] = INPUT_FORMAT.format(rating=int(r["rating"]), property_name=r["property_name"] or "",
                                         text=r["text"])
        r["y_type"] = TYPES.index(r["review_type"])
        r["y_topic"] = [CLASSES.index(r["topics"].get(t) or "none") for t in TOPICS]
    return rows


def batches(rows, tok, max_length, batch_size, shuffle, seed):
    """Length-bucketed batches (similar lengths together -> less padding), order shuffled."""
    idx = list(range(len(rows)))
    if shuffle:
        random.Random(seed).shuffle(idx)
        chunks = [idx[i:i + batch_size * 50] for i in range(0, len(idx), batch_size * 50)]
        idx = [j for c in chunks for j in sorted(c, key=lambda k: len(rows[k]["input"]))]
    else:
        idx.sort(key=lambda k: len(rows[k]["input"]))
    groups = [idx[i:i + batch_size] for i in range(0, len(idx), batch_size)]
    if shuffle:
        random.Random(seed + 1).shuffle(groups)
    for g in groups:
        enc = tok([rows[k]["input"] for k in g], truncation=True, max_length=max_length, padding=True,
                  return_tensors="pt")
        yield g, enc, torch.tensor([rows[k]["y_type"] for k in g]), torch.tensor([rows[k]["y_topic"] for k in g])


@torch.no_grad()
def predict(model, rows, tok, args, device, amp_dtype):
    model.eval()
    type_p = np.zeros((len(rows), len(TYPES)), np.float32)
    topic_p = np.zeros((len(rows), len(TOPICS), len(CLASSES)), np.float32)
    for g, enc, _, _ in batches(rows, tok, args.max_length, args.batch_size * 2, False, 0):
        with torch.autocast("cuda", dtype=amp_dtype, enabled=amp_dtype is not None):
            t, p = model(**{k: v.to(device) for k, v in enc.items()})
        type_p[g] = torch.softmax(t.float(), -1).cpu().numpy()
        topic_p[g] = torch.softmax(p.float(), -1).cpu().numpy()
    model.train()
    return type_p, topic_p


def decide(type_p, topic_p, thresholds):
    types = type_p.argmax(1)
    lab = topic_p.argmax(2)
    for j, t in enumerate(TOPICS):
        th = thresholds.get(t)
        if th:
            pn, pp = topic_p[:, j, 2], topic_p[:, j, 1]
            lab[:, j] = np.where(pn >= th["neg"], 2, np.where(pp >= th["pos"], 1, 0))
    generic, shout = types == TYPES.index("generic"), types == TYPES.index("staff_shoutout")
    sm = TOPICS.index("staff_management")
    lab[generic | shout] = np.where(np.arange(len(TOPICS)) == sm, lab[generic | shout], 0)
    lab[generic, sm] = 0
    forced = shout & (lab[:, sm] == 0)
    lab[forced, sm] = np.where(topic_p[forced, sm, 1] >= topic_p[forced, sm, 2], 1, 2)
    return types, lab


def f1(y, p, c):
    tp = ((y == c) & (p == c)).sum()
    denom = (y == c).sum() + (p == c).sum()
    return 2 * tp / denom if denom else float("nan")


def metrics(rows, types, lab):
    y_type = np.array([r["y_type"] for r in rows])
    y = np.array([r["y_topic"] for r in rows])
    per = {}
    for j, t in enumerate(TOPICS):
        per[t] = {"f1_pos": f1(y[:, j], lab[:, j], 1), "f1_neg": f1(y[:, j], lab[:, j], 2),
                  "rate_pos_label": float((y[:, j] == 1).mean()), "rate_pos_pred": float((lab[:, j] == 1).mean()),
                  "rate_neg_label": float((y[:, j] == 2).mean()), "rate_neg_pred": float((lab[:, j] == 2).mean())}
    vals = [v for t in TOPICS for v in (per[t]["f1_pos"], per[t]["f1_neg"]) if not math.isnan(v)]
    return {"n": len(rows), "type_accuracy": float((types == y_type).mean()),
            "topic_macro_f1_posneg": float(np.mean(vals)), "per_topic": per}


def tune_thresholds(rows, topic_p):
    """Per topic: t_neg maximizing neg F1, then t_pos maximizing pos F1 given t_neg."""
    y = np.array([r["y_topic"] for r in rows])
    out = {}
    for j, t in enumerate(TOPICS):
        if (y[:, j] == 2).sum() < MIN_SUPPORT or (y[:, j] == 1).sum() < MIN_SUPPORT:
            continue
        pn, pp = topic_p[:, j, 2], topic_p[:, j, 1]
        t_neg = max(GRID, key=lambda g: (f1(y[:, j], np.where(pn >= g, 2, 0), 2), -abs(g - 0.5)))
        t_pos = max(GRID, key=lambda g: (f1(y[:, j], np.where(pn >= t_neg, 2, np.where(pp >= g, 1, 0)), 1),
                                         -abs(g - 0.5)))
        out[t] = {"neg": float(t_neg), "pos": float(t_pos)}
    return out


def crossfit(rows, type_p, topic_p, seed):
    """Split validation properties in two; tune on one half, score the other; final thresholds use all of val."""
    places = sorted({r["place_id"] for r in rows})
    random.Random(seed).shuffle(places)
    half = set(places[: len(places) // 2])
    a = np.array([r["place_id"] in half for r in rows])
    types = np.zeros(len(rows), int)
    lab = np.zeros((len(rows), len(TOPICS)), int)
    for tune, score in ((a, ~a), (~a, a)):
        th = tune_thresholds([r for r, m in zip(rows, tune) if m], topic_p[tune])
        types[score], lab[score] = decide(type_p[score], topic_p[score], th)
    return metrics(rows, types, lab)


def main(args):
    torch.manual_seed(args.seed)
    random.seed(args.seed)
    np.random.seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cpu" or args.precision == "fp32":
        amp_dtype = None
    elif args.precision == "fp16" or (args.precision == "auto" and not torch.cuda.is_bf16_supported()):
        amp_dtype = torch.float16  # T4: no bf16
    else:
        amp_dtype = torch.bfloat16
    print(f"device {device} {torch.cuda.get_device_name(0) if device == 'cuda' else ''} amp {amp_dtype}", flush=True)

    rows = load(args.data)
    train = [r for r in rows if r["split"] == "train"]
    val = [r for r in rows if r["split"] == "val"]
    if args.limit:
        train, val = train[: args.limit], val[: max(args.limit // 4, 50)]
    assert not ({r["place_id"] for r in train} & {r["place_id"] for r in val}), "property in both train and val"
    tok = AutoTokenizer.from_pretrained(args.encoder)
    n_long = sum(len(tok(r["input"])["input_ids"]) > args.max_length for r in train[:3000])
    print(f"train {len(train)}  val {len(val)}  (sample: {n_long / min(len(train), 3000):.1%} of train inputs "
          f"longer than {args.max_length} tokens, truncated)", flush=True)

    model = Classifier(args.encoder, args.dropout).to(device)
    assert all(p.dtype == torch.float32 for p in model.parameters()), "weights must be fp32"
    if args.grad_checkpointing:
        model.encoder.gradient_checkpointing_enable()
    head_params = list(model.type_head.parameters()) + list(model.topic_head.parameters())
    no_decay = lambda n: n.endswith("bias") or "LayerNorm" in n or "layernorm" in n
    enc = list(model.encoder.named_parameters())
    opt = torch.optim.AdamW([
        {"params": [p for n, p in enc if not no_decay(n)], "lr": args.lr, "weight_decay": args.wd},
        {"params": [p for n, p in enc if no_decay(n)], "lr": args.lr, "weight_decay": 0.0},
        {"params": head_params, "lr": args.head_lr, "weight_decay": 0.0},
    ])
    steps_per_epoch = math.ceil(len(train) / args.batch_size / args.grad_accum)
    total = args.max_steps or steps_per_epoch * args.epochs
    sched = get_linear_schedule_with_warmup(opt, int(total * args.warmup), total)
    scaler = torch.amp.GradScaler("cuda", enabled=amp_dtype == torch.float16)
    ce = nn.CrossEntropyLoss()
    # per-topic class weights (spec, docs/labeling_and_training.md): inverse square root of class frequency in the
    # training split, scaled so the average weight over training examples is 1. Most topics are mostly "none".
    y_all = np.array([r["y_topic"] for r in train])
    class_w = []
    for j in range(len(TOPICS)):
        freq = np.array([(y_all[:, j] == c).mean() for c in range(len(CLASSES))]).clip(min=1e-4)
        w = freq ** -0.5 if args.class_weights == "sqrt_inv" else np.ones(len(CLASSES))
        class_w.append(torch.tensor(w / (freq * w).sum(), dtype=torch.float32, device=device))
    print("class weights [none, pos, neg] e.g. location:", class_w[TOPICS.index("location")].cpu().numpy().round(2),
          flush=True)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    history, step, t0 = [], 0, time.time()
    model.train()
    for epoch in range(1, args.epochs + 1):
        running, n_batches = 0.0, 0
        for b, (_, enc_b, y_type, y_topic) in enumerate(
                batches(train, tok, args.max_length, args.batch_size, True, args.seed + epoch)):
            enc_b = {k: v.to(device) for k, v in enc_b.items()}
            with torch.autocast("cuda", dtype=amp_dtype, enabled=amp_dtype is not None):
                t_logits, p_logits = model(**enc_b)
            y_topic = y_topic.to(device)
            topic_loss = sum(nn.functional.cross_entropy(p_logits[:, j].float(), y_topic[:, j], weight=class_w[j])
                             for j in range(len(TOPICS)))
            if args.topic_loss == "mean":
                topic_loss = topic_loss / len(TOPICS)
            loss = ce(t_logits.float(), y_type.to(device)) + topic_loss
            if not torch.isfinite(loss):
                raise FloatingPointError(f"loss is {loss.item()} at epoch {epoch} batch {b}")
            scaler.scale(loss / args.grad_accum).backward()
            running += loss.item()
            n_batches += 1
            if (b + 1) % args.grad_accum == 0:
                scaler.unscale_(opt)
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                scaler.step(opt)
                scaler.update()
                opt.zero_grad(set_to_none=True)
                sched.step()
                step += 1
                if step % args.log_every == 0:
                    print(f"epoch {epoch} step {step}/{total} loss {running / n_batches:.4f} "
                          f"{time.time() - t0:.0f}s", flush=True)
                if args.max_steps and step >= args.max_steps:
                    break
        type_p, topic_p = predict(model, val, tok, args, device, amp_dtype)
        m = metrics(val, *decide(type_p, topic_p, {}))
        history.append({"epoch": epoch, "train_loss": running / max(n_batches, 1),
                        "val_type_accuracy": m["type_accuracy"], "val_topic_f1_argmax": m["topic_macro_f1_posneg"]})
        print(f"== epoch {epoch}: train loss {history[-1]['train_loss']:.4f}  val type acc "
              f"{m['type_accuracy']:.3f}  val topic F1 (argmax) {m['topic_macro_f1_posneg']:.3f}", flush=True)
        if args.max_steps and step >= args.max_steps:
            break

    # final model = last epoch (no model selection on val, so val stays usable for thresholds and reporting)
    type_p, topic_p = predict(model, val, tok, args, device, amp_dtype)
    thresholds = tune_thresholds(val, topic_p)
    final = {"argmax": metrics(val, *decide(type_p, topic_p, {})),
             "thresholds_crossfit": crossfit(val, type_p, topic_p, args.seed),
             "thresholds_in_sample": metrics(val, *decide(type_p, topic_p, thresholds))}
    print(f"val topic F1: argmax {final['argmax']['topic_macro_f1_posneg']:.3f}  thresholds (cross-fitted) "
          f"{final['thresholds_crossfit']['topic_macro_f1_posneg']:.3f}", flush=True)

    model.encoder.save_pretrained(out / "encoder")
    tok.save_pretrained(out / "encoder")
    torch.save({"type_head": {k: v.cpu() for k, v in model.type_head.state_dict().items()},
                "topic_head": {k: v.cpu() for k, v in model.topic_head.state_dict().items()}}, out / "heads.pt")
    (out / "thresholds.json").write_text(json.dumps(thresholds, indent=2), encoding="utf-8")
    (out / "config.json").write_text(json.dumps({
        "encoder": args.encoder, "label_schema_version": "v1.2", "review_types": TYPES, "topics": TOPICS,
        "topic_classes": CLASSES, "input_format": INPUT_FORMAT, "max_length": args.max_length, "pooling": "cls",
        "topic_layout": "topic_major", "train_data": Path(args.data).name, "n_train": len(train), "n_val": len(val),
        "args": vars(args), "final_epoch": len(history)}, indent=2), encoding="utf-8")
    (out / "metrics.json").write_text(json.dumps({"history": history, "val": final}, indent=2), encoding="utf-8")
    np.savez_compressed(out / "val_probabilities.npz", review_id=np.array([r["review_id"] for r in val]),
                        type_p=type_p, topic_p=topic_p)  # lets the local inference code be checked against Colab
    print(f"saved to {out} in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--encoder", default="microsoft/deberta-v3-base")
    ap.add_argument("--max-length", type=int, default=512)
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--grad-accum", type=int, default=1)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--head-lr", type=float, default=1e-4)
    ap.add_argument("--wd", type=float, default=0.01)
    ap.add_argument("--warmup", type=float, default=0.06)
    ap.add_argument("--dropout", type=float, default=0.1)
    ap.add_argument("--grad-checkpointing", action="store_true")
    ap.add_argument("--topic-loss", choices=["sum", "mean"], default="sum",
                    help="sum (spec): CE(type) + sum of the 14 topic CEs; mean: + their mean (underfits topics)")
    ap.add_argument("--class-weights", choices=["sqrt_inv", "none"], default="sqrt_inv",
                    help="per-topic class weights, inverse sqrt of class frequency (spec)")
    ap.add_argument("--precision", choices=["auto", "bf16", "fp16", "fp32"], default="auto",
                    help="autocast dtype; auto = bf16 if the GPU supports it (A100/L4), else fp16 (T4)")
    ap.add_argument("--max-steps", type=int, default=0, help="stop early (smoke test)")
    ap.add_argument("--limit", type=int, default=0, help="use only the first N training rows (smoke test)")
    ap.add_argument("--log-every", type=int, default=50)
    ap.add_argument("--seed", type=int, default=42)
    main(ap.parse_args())
