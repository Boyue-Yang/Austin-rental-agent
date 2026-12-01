"""Build the review retrieval index (offline, rebuildable at any time).

    python -m src.retrieval.build_index

Input: English reviews in `reviews` that belong to a property in `properties` (Google Maps, ApartmentRatings
matched to Google, apartments.com). Non-English Google reviews and unmatched AR complexes are skipped.
Output (data/processed/index/, separate from the main DB):
    review_index.db   chunks (one row per chunk, chunk_id = row of the embedding matrix), reviews (full text),
                      chunks_fts (FTS5, porter stemming) for BM25
    embeddings.npy    float16 [n_chunks, 768], L2-normalised, bge-base-en-v1.5
    meta.json         model, counts, chunking parameters, build time
Embeddings are reused by chunk-text hash, so a rebuild only encodes new or changed chunks.
"""
import argparse
import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime, timezone

import numpy as np

from src import config
from src.analysis.text import clean_text

INDEX_DIR = config.DB_PATH.parent / "index"
INDEX_DB = INDEX_DIR / "review_index.db"
EMB_PATH = INDEX_DIR / "embeddings.npy"
META_PATH = INDEX_DIR / "meta.json"
MODEL = "BAAI/bge-base-en-v1.5"

WHOLE_MAX = 600      # reviews up to this many characters are a single chunk
WINDOW_TARGET = 500  # longer reviews: windows of consecutive sentences of about this size, 1 sentence overlap
HARD_MAX = 900       # a "sentence" longer than this (no punctuation) is cut on word boundaries
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def split_long(sentence: str) -> list[str]:
    if len(sentence) <= HARD_MAX:
        return [sentence]
    out, cur = [], []
    for word in sentence.split():
        cur.append(word)
        if sum(len(w) + 1 for w in cur) >= WINDOW_TARGET:
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def chunk_review(text: str) -> list[str]:
    if len(text) <= WHOLE_MAX:
        return [text]
    sentences = [p for s in SENT_SPLIT.split(text) if s.strip() for p in split_long(s.strip())]
    chunks, start = [], 0
    while start < len(sentences):
        end, size = start, 0
        while end < len(sentences) and (size < WINDOW_TARGET or end == start):
            size += len(sentences[end]) + 1
            end += 1
        chunks.append(" ".join(sentences[start:end]))
        if end >= len(sentences):
            break
        start = max(end - 1, start + 1)  # overlap one sentence
    return chunks


def load_reviews() -> list[dict]:
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    rows = conn.execute("""
        SELECT r.source, r.review_id, r.place_id, r.rating, r.posted_at, r.title, r.text, r.owner_reply,
               r.source_url
        FROM reviews r JOIN properties p ON p.place_id = r.place_id
        WHERE r.text IS NOT NULL AND (r.source <> 'google_maps' OR r.language LIKE 'en%')
        ORDER BY r.source, r.review_id
    """).fetchall()
    conn.close()
    keys = ("source", "review_id", "place_id", "rating", "posted_at", "title", "text", "owner_reply", "source_url")
    out = []
    for row in rows:
        r = dict(zip(keys, row))
        r["text"] = clean_text(r["text"])
        r["posted_at"] = (r["posted_at"] or "")[:10] or None
        if r["text"]:
            out.append(r)
    return out


def old_vectors() -> dict[str, np.ndarray]:
    if not (INDEX_DB.exists() and EMB_PATH.exists()):
        return {}
    conn = sqlite3.connect(INDEX_DB)
    try:
        hashes = [h for (h,) in conn.execute("SELECT text_hash FROM chunks ORDER BY chunk_id")]
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
    emb = np.load(EMB_PATH)
    return dict(zip(hashes, emb)) if len(hashes) == len(emb) else {}


def build(batch_size: int) -> None:
    t0 = time.time()
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    reviews = load_reviews()
    chunks = []
    for r in reviews:
        for i, text in enumerate(chunk_review(r["text"])):
            chunks.append({"source": r["source"], "review_id": r["review_id"], "place_id": r["place_id"],
                           "posted_at": r["posted_at"], "rating": r["rating"], "chunk_idx": i, "text": text,
                           "text_hash": hashlib.sha1(text.encode("utf-8")).hexdigest()})
    print(f"{len(reviews)} reviews -> {len(chunks)} chunks", flush=True)

    cache = old_vectors()
    todo = [i for i, c in enumerate(chunks) if c["text_hash"] not in cache]
    print(f"{len(chunks) - len(todo)} embeddings reused, {len(todo)} to encode", flush=True)
    emb = np.zeros((len(chunks), 768), dtype=np.float16)
    for i, c in enumerate(chunks):
        if c["text_hash"] in cache:
            emb[i] = cache[c["text_hash"]]
    if todo:
        import torch
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(MODEL, device="cuda" if torch.cuda.is_available() else "cpu")
        # Passages are encoded without bge's query instruction; queries get it at search time.
        vecs = model.encode([chunks[i]["text"] for i in todo], batch_size=batch_size, normalize_embeddings=True,
                            show_progress_bar=True, convert_to_numpy=True)
        emb[todo] = vecs.astype(np.float16)

    tmp = INDEX_DB.with_suffix(".tmp.db")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    conn.executescript("""
        CREATE TABLE reviews (source TEXT, review_id TEXT, place_id TEXT, rating REAL, posted_at TEXT,
                              title TEXT, text TEXT, owner_reply TEXT, source_url TEXT,
                              PRIMARY KEY (source, review_id));
        CREATE TABLE chunks (chunk_id INTEGER PRIMARY KEY, source TEXT, review_id TEXT, place_id TEXT,
                             posted_at TEXT, rating REAL, chunk_idx INTEGER, text TEXT, text_hash TEXT);
        CREATE INDEX idx_chunks_place ON chunks(place_id);
        CREATE VIRTUAL TABLE chunks_fts USING fts5(text, content='chunks', content_rowid='chunk_id',
                                                   tokenize='porter unicode61');
    """)
    conn.executemany("INSERT INTO reviews VALUES (?,?,?,?,?,?,?,?,?)",
                     [tuple(r[k] for k in ("source", "review_id", "place_id", "rating", "posted_at", "title",
                                           "text", "owner_reply", "source_url")) for r in reviews])
    conn.executemany("INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?)",
                     [(i, c["source"], c["review_id"], c["place_id"], c["posted_at"], c["rating"], c["chunk_idx"],
                       c["text"], c["text_hash"]) for i, c in enumerate(chunks)])
    conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('rebuild')")
    conn.commit()
    conn.close()
    np.save(EMB_PATH, emb)
    tmp.replace(INDEX_DB)
    by_source = {}
    for r in reviews:
        by_source[r["source"]] = by_source.get(r["source"], 0) + 1
    META_PATH.write_text(json.dumps({
        "model": MODEL, "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reviews": len(reviews), "reviews_by_source": by_source, "chunks": len(chunks),
        "chunking": {"whole_max": WHOLE_MAX, "window_target": WINDOW_TARGET, "overlap_sentences": 1},
    }, indent=2), encoding="utf-8")
    print(f"index built in {time.time() - t0:.0f}s -> {INDEX_DIR}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--batch-size", type=int, default=128)
    build(ap.parse_args().batch_size)
