"""Message Batches mode for llm_label.py: same model, prompt, JSON schema and cache, at 50% of the token price.

    python -m src.labeling.llm_label --input <csv> --model <model> --batch submit  --max-cost <usd>
    python -m src.labeling.llm_label --input <csv> --model <model> --batch collect --max-cost <usd> [--wait]

submit
    One request per review that is not cached yet. custom_id is a short hash of the review_id (Google review ids
    can be longer than the 64 characters a custom_id allows); the mapping is kept in the state file.
    Requests are split into batches of BATCH_SIZE (a batch holds at most 256 MB, and every request repeats the
    ~19 KB system prompt). The system prompt is cached with the 1-hour TTL, because requests in a batch run
    spread over time and the 5-minute entry would often expire between them. Cache hits in a batch are
    best-effort, so the cost check assumes none unless --cache-hit-rate says otherwise; submit refuses when the
    estimate is above --max-cost. Batch ids go to <cache dir>/batches.json. Refuses while an earlier batch is
    not collected yet, so the same reviews are never sent twice.
collect
    Checks every batch in the state file. When all have ended, downloads the results, runs each one through the
    same parse / consistency check as the normal mode and writes the valid ones to the per-review cache
    (the same files the normal mode reads). Errored, expired, refused and rule-violating results are listed and
    not cached, so the normal mode then labels them, with its usual one retry; llm_label runs that right after
    collect, capped by --max-cost. Prints the actual cost and the measured cache hit rate.
"""
import hashlib
import json
import time
from datetime import datetime, timezone

from src.labeling import llm_label as L

BATCH_SIZE = 4000
CACHE_TTL = "1h"
# Rough offline token estimates (no API call): the guideline is markdown-heavy, about 2.4 characters per
# token as measured on prompt p5 (19,384 chars = 8,041 tokens); used for reviews too, which overestimates them.
CHARS_PER_TOKEN = 2.4
DEFAULT_OUTPUT_TOKENS = 500  # measured p5 dev averages: Haiku 401, Sonnet 141


def custom_id(review_id: str) -> str:
    return "r" + hashlib.sha1(review_id.encode()).hexdigest()[:32]


def state_path(labeler):
    return labeler.cache_dir / "batches.json"


def load_state(labeler) -> dict:
    p = state_path(labeler)
    return json.loads(p.read_text()) if p.exists() else {"batches": []}


def save_state(labeler, state: dict) -> None:
    state_path(labeler).write_text(json.dumps(state, indent=1))


def avg_output_tokens(labeler) -> float:
    """Mean output tokens of the responses already cached for this model and prompt, else a default."""
    outs = []
    for f in labeler.cache_dir.glob("*.json"):
        if f.name == "batches.json":
            continue
        rec = json.loads(f.read_text())
        outs += [a["usage"].get("output_tokens") or 0 for a in rec.get("attempts", [])]
    return sum(outs) / len(outs) if outs else DEFAULT_OUTPUT_TOKENS


def estimate(labeler, rows, cache_hit_rate: float) -> dict:
    """Batch cost estimate in USD: worst case (no cache hits) and with the given cache hit rate."""
    pin, pout, pread = L.PRICES[labeler.model]
    sys_tok = len(labeler.system) / CHARS_PER_TOKEN
    user_tok = sum(len(L.user_message(r)) for r in rows) / CHARS_PER_TOKEN
    out_tok = avg_output_tokens(labeler) * len(rows)
    base = (user_tok * pin + out_tok * pout) / 1e6
    miss = len(rows) * sys_tok * pin * 2 / 1e6   # every request writes the 1-hour cache entry
    hit = len(rows) * sys_tok * pread / 1e6      # every request reads it
    worst = (base + miss) * L.BATCH_DISCOUNT
    assumed = (base + cache_hit_rate * hit + (1 - cache_hit_rate) * miss) * L.BATCH_DISCOUNT
    return {"worst": worst, "assumed": assumed, "best": (base + hit) * L.BATCH_DISCOUNT}


def submit(df, labeler, max_cost: float, cache_hit_rate: float = 0.0) -> list[str]:
    state = load_state(labeler)
    pending = [b["id"] for b in state["batches"] if not b.get("collected")]
    if pending:
        raise SystemExit(f"batches not collected yet: {', '.join(pending)}; run --batch collect first")
    rows = [r for r in df.itertuples() if not (labeler.cache_dir / f"{r.review_id}.json").exists()]
    if not rows:
        print("nothing to submit: every review is cached")
        return []
    est = estimate(labeler, rows, cache_hit_rate)
    print(f"{len(df)} reviews, {len(df) - len(rows)} cached, {len(rows)} to submit with {labeler.model} "
          f"(effort {labeler.effort}, batch price). Estimated cost: ${est['assumed']:.2f} at cache hit rate "
          f"{cache_hit_rate:.0%} (worst case ${est['worst']:.2f}, all hits ${est['best']:.2f}); max ${max_cost:.2f}")
    if est["assumed"] > max_cost:
        raise SystemExit("estimate is above --max-cost: nothing submitted (raise --max-cost, set --cache-hit-rate "
                         "from a measured batch, or submit fewer reviews with --limit)")
    ids = []
    for start in range(0, len(rows), BATCH_SIZE):
        chunk = rows[start:start + BATCH_SIZE]
        requests = [{"custom_id": custom_id(r.review_id),
                     "params": labeler.params([{"role": "user", "content": L.user_message(r)}], cache_ttl=CACHE_TTL)}
                    for r in chunk]
        batch = labeler.client.messages.batches.create(requests=requests)
        state["batches"].append({"id": batch.id, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                 "n": len(chunk), "collected": False,
                                 "review_ids": {custom_id(r.review_id): r.review_id for r in chunk}})
        save_state(labeler, state)  # after every batch, so an error later never loses an id
        ids.append(batch.id)
        print(f"  submitted {batch.id}: {len(chunk)} requests")
    print(f"state -> {state_path(labeler)}; run --batch collect later (most batches end within an hour, at most 24 h)")
    return ids


def collect(labeler, wait: bool = False, poll_seconds: int = 60) -> list[str] | None:
    """Collect the uncollected batches once all have ended. Returns the review_ids that failed or broke the
    rules (for the normal-mode retry), or None while batches are still processing."""
    state = load_state(labeler)
    todo = [b for b in state["batches"] if not b.get("collected")]
    if not todo:
        print("no uncollected batches")
        return []
    while True:
        status = {b["id"]: labeler.client.messages.batches.retrieve(b["id"]) for b in todo}
        for bid, s in status.items():
            c = s.request_counts
            print(f"  {bid}: {s.processing_status} (processing {c.processing}, succeeded {c.succeeded}, "
                  f"errored {c.errored}, expired {c.expired}, canceled {c.canceled})")
        if all(s.processing_status == "ended" for s in status.values()):
            break
        if not wait:
            print("not all batches have ended; run collect again later (or pass --wait)")
            return None
        time.sleep(poll_seconds)

    cost, n_ok, failed, unknown, hits, reads = 0.0, 0, {}, [], 0, 0
    for b in todo:
        by_cid = b["review_ids"]
        for res in labeler.client.messages.batches.results(b["id"]):
            rid = by_cid.get(res.custom_id)
            if rid is None:
                unknown.append(res.custom_id)
                continue
            if res.result.type != "succeeded":
                err = getattr(res.result, "error", None)
                failed[rid] = f"{res.result.type}" + (f" ({err.error.type})" if getattr(err, "error", None) else "")
                continue
            msg = res.result.message
            attempt = L.attempt_record(msg)
            c = L.call_cost(labeler.model, attempt["usage"], batch=True)
            cost += c
            reads += 1
            hits += bool(attempt["usage"].get("cache_read_input_tokens"))
            result, errors = L.check(msg)
            if errors:
                failed[rid] = "; ".join(errors)
                continue
            rec = labeler.record(_Row(rid), result, errors, c, [attempt], via=f"batch:{b['id']}")
            (labeler.cache_dir / f"{rid}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
            n_ok += 1
        b["collected"] = True
        b["collected_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        save_state(labeler, state)
    line = f"collected {n_ok} valid labels into the cache; actual cost ${cost:.4f}"
    if reads:
        line += f" (${cost / reads * 1000:.2f} per 1,000 reviews); cache hit rate {hits / reads:.0%}"
    print(line)
    print(f"{len(failed)} failed or invalid (not cached; the normal mode retries them):")
    for rid, why in list(failed.items())[:20]:
        print(f"  {rid}: {why}")
    if len(failed) > 20:
        print(f"  ... {len(failed) - 20} more")
    if unknown:
        print(f"{len(unknown)} results with an unknown custom_id were ignored: {unknown[:5]}")
    return list(failed)


class _Row:
    def __init__(self, review_id):
        self.review_id = review_id
