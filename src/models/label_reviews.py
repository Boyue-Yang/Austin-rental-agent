"""Label reviews with review_classifier_v1 and store them in review_labels / review_topics.

    python -m src.models.label_reviews              # all English Google reviews of properties (backs up the DB)
    python -m src.models.label_reviews --limit 200  # quick test, no DB write
    python -m src.models.label_reviews --model-dir models/review_classifier_v2
    python -m src.models.label_reviews --version review_classifier_v1_chunked   # v1 with chunked long reviews

Long reviews are split into pieces that fit max_length (see ReviewClassifier.predict); --no-chunk truncates.

Scope: English Google Maps reviews only, the distribution the model was trained on. ApartmentRatings and
apartments.com reviews are not labeled until the model has been checked on them.
Rows of the same model_version are replaced; other versions are kept.
"""
import argparse
import sqlite3
import time
from pathlib import Path

from src import config
from src.models.review_classifier import MODEL_DIR, ReviewClassifier


def load(limit: int | None) -> list[tuple]:
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    rows = conn.execute("""
        SELECT r.source, r.review_id, r.rating, p.name, r.text
        FROM reviews r JOIN properties p ON p.place_id = r.place_id
        WHERE r.source = 'google_maps' AND r.language LIKE 'en%' AND r.text IS NOT NULL AND r.rating IS NOT NULL
        ORDER BY r.review_id
    """ + (f" LIMIT {int(limit)}" if limit else "")).fetchall()
    conn.close()
    return rows


def run(limit: int | None, batch_size: int, model_dir: Path, chunk: bool, version: str | None) -> None:
    from src.db.schema import _backup, connect
    t0 = time.time()
    rows = load(limit)
    clf = ReviewClassifier(model_dir)
    if version:
        clf.version = version
    print(f"{len(rows)} reviews; model {clf.version} on {clf.device}; chunking {'on' if chunk else 'off'}", flush=True)
    types, labels, type_p, topic_p = clf.predict([r[2:5] for r in rows], batch_size, chunk)
    print(f"predicted in {time.time() - t0:.0f}s", flush=True)
    counts = {t: types.count(t) for t in clf.types}
    print("review types:", counts)
    if limit:
        print("test run (--limit): nothing written")
        return
    conn = connect()
    _backup(conn, "review_labels")
    try:
        conn.execute("BEGIN")
        conn.execute("DELETE FROM review_topics WHERE model_version = ?", (clf.version,))
        conn.execute("DELETE FROM review_labels WHERE model_version = ?", (clf.version,))
        conn.executemany("INSERT INTO review_labels VALUES (?,?,?,?,?,?,?,?)",
                         [(r[0], r[1], types[i], *map(float, type_p[i]), clf.version) for i, r in enumerate(rows)])
        conn.executemany("INSERT INTO review_topics VALUES (?,?,?,?,?,?,?,?)",
                         [(r[0], r[1], topic, labels[i][j], *map(float, topic_p[i, j]), clf.version)
                          for i, r in enumerate(rows) for j, topic in enumerate(clf.topics)])
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
    print(f"stored {len(rows)} review labels and {len(rows) * len(clf.topics)} topic labels "
          f"in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--model-dir", type=Path, default=MODEL_DIR)
    ap.add_argument("--no-chunk", action="store_true", help="truncate long reviews instead of splitting them")
    ap.add_argument("--version", help="model_version to store (default: model folder name)")
    args = ap.parse_args()
    run(args.limit, args.batch_size, args.model_dir, not args.no_chunk, args.version)
