"""Hybrid review search: filter by metadata, then BM25 (FTS5) + bge vectors, fused with reciprocal rank fusion.

    python -m src.retrieval.search "roaches bugs pest control" --property Castilian --since 2023-01-01
    python -m src.retrieval.search "package theft" --mode vector -k 5

The query must be English (the agent rewrites the user's question into English review-style keywords).
Results are one per review (its best-matching chunk), with the full review text for citation.
"""
import argparse
import re
import sqlite3
from functools import lru_cache

import numpy as np

from src import config
from src.retrieval.build_index import EMB_PATH, INDEX_DB, MODEL

QUERY_PREFIX = "Represent this sentence for searching relevant passages: "  # bge instruction, queries only
RRF_K = 60
POOL = 100  # candidates taken from each retriever before fusion
DUP_COS = 0.9  # chunks this similar are treated as the same review cross-posted on another site
WORD = re.compile(r"[A-Za-z0-9']+")


class ReviewIndex:
    def __init__(self):
        if not INDEX_DB.exists():
            raise FileNotFoundError("Run python -m src.retrieval.build_index first")
        self.db = sqlite3.connect(f"file:{INDEX_DB}?mode=ro", uri=True, check_same_thread=False)
        self.emb = np.load(EMB_PATH).astype(np.float32)
        main = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
        self.names = dict(main.execute("SELECT place_id, name FROM properties"))
        main.close()
        self._model = None

    @property
    def model(self):
        if self._model is None:
            import torch
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(MODEL, device="cuda" if torch.cuda.is_available() else "cpu")
        return self._model

    def _filters(self, place_ids, sources, since, until, min_rating, max_rating) -> tuple[str, list]:
        where, params = [], []
        if place_ids:
            where.append(f"c.place_id IN ({','.join('?' * len(place_ids))})")
            params += list(place_ids)
        if sources:
            where.append(f"c.source IN ({','.join('?' * len(sources))})")
            params += list(sources)
        if since:
            where.append("c.posted_at >= ?")
            params.append(since)
        if until:
            where.append("c.posted_at <= ?")
            params.append(until)
        if min_rating is not None:
            where.append("c.rating >= ?")
            params.append(min_rating)
        if max_rating is not None:
            where.append("c.rating <= ?")
            params.append(max_rating)
        return (" AND ".join(where) or "1"), params

    def _bm25(self, query: str, where: str, params: list) -> list[int]:
        words = [w for w in WORD.findall(query.lower()) if len(w) > 1]
        if not words:
            return []
        match = " OR ".join(f'"{w}"' for w in words)
        rows = self.db.execute(
            f"SELECT c.chunk_id FROM chunks_fts JOIN chunks c ON c.chunk_id = chunks_fts.rowid "
            f"WHERE chunks_fts MATCH ? AND {where} ORDER BY bm25(chunks_fts) LIMIT {POOL}", [match, *params])
        return [r[0] for r in rows]

    def _vector(self, query: str, where: str, params: list) -> list[int]:
        q = self.model.encode(QUERY_PREFIX + query, normalize_embeddings=True).astype(np.float32)
        if where == "1":
            ids = None
            scores = self.emb @ q
        else:
            ids = np.array([r[0] for r in self.db.execute(f"SELECT c.chunk_id FROM chunks c WHERE {where}", params)],
                           dtype=np.int64)
            if not len(ids):
                return []
            scores = self.emb[ids] @ q
        top = np.argsort(-scores)[:POOL]
        return (top if ids is None else ids[top]).tolist()

    def search(self, query: str, place_ids=None, sources=None, since=None, until=None, min_rating=None,
               max_rating=None, k: int = 8, mode: str = "hybrid") -> list[dict]:
        where, params = self._filters(place_ids, sources, since, until, min_rating, max_rating)
        ranked = []
        if mode in ("hybrid", "bm25"):
            ranked.append(self._bm25(query, where, params))
        if mode in ("hybrid", "vector"):
            ranked.append(self._vector(query, where, params))
        fused: dict[int, float] = {}
        for lst in ranked:
            for rank, cid in enumerate(lst):
                fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)
        results, seen, picked = [], set(), []
        for cid in sorted(fused, key=lambda c: -fused[c]):
            c = self.db.execute("SELECT source, review_id, place_id, posted_at, rating, text FROM chunks "
                                "WHERE chunk_id = ?", (cid,)).fetchone()
            if (c[0], c[1]) in seen:
                continue  # one result per review: its best chunk
            # The same person often posts the same review on several sites: drop near-duplicates.
            if picked and float(np.max(self.emb[picked] @ self.emb[cid])) >= DUP_COS:
                continue
            seen.add((c[0], c[1]))
            picked.append(cid)
            r = self.db.execute("SELECT title, text, owner_reply, source_url FROM reviews WHERE source=? AND review_id=?",
                                (c[0], c[1])).fetchone()
            results.append({"source": c[0], "review_id": c[1], "place_id": c[2],
                            "property_name": self.names.get(c[2]), "posted_at": c[3], "rating": c[4],
                            "snippet": c[5], "title": r[0], "text": r[1], "owner_reply": r[2], "source_url": r[3],
                            "score": round(fused[cid], 5)})
            if len(results) >= k:
                break
        return results


@lru_cache(maxsize=1)
def get_index() -> ReviewIndex:
    return ReviewIndex()


def search_reviews(query: str, **kwargs) -> list[dict]:
    """Entry point for the agent tool."""
    return get_index().search(query, **kwargs)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("query")
    ap.add_argument("--property", help="name substring (demo only; the agent passes place_ids)")
    ap.add_argument("--source", action="append", choices=("google_maps", "apartmentratings", "apartments_com"))
    ap.add_argument("--since")
    ap.add_argument("--mode", default="hybrid", choices=("hybrid", "bm25", "vector"))
    ap.add_argument("-k", type=int, default=5)
    args = ap.parse_args()
    index = get_index()
    pids = [p for p, n in index.names.items() if args.property and args.property.lower() in (n or "").lower()]
    if args.property:
        print("properties:", [index.names[p] for p in pids])
    for r in index.search(args.query, place_ids=pids or None, sources=args.source, since=args.since, k=args.k,
                          mode=args.mode):
        print(f"\n[{r['score']}] {r['property_name']} | {r['source']} | {r['posted_at']} | {r['rating']}*")
        print("  " + r["snippet"][:400].replace("\n", " "))
