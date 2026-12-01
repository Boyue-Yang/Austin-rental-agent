"""Reddit posts and comments about our properties, via the free Arctic Shift archive API.

Two API calls work together:
  1. /api/posts/search?subreddit=..&title=<property name>   -> posts whose title names a property
  2. /api/comments/tree?link_id=<post id>                    -> every comment under such a post
(Full-text search, `query=` / comment `body=`, times out on the server, so titles are searched.)
Bulk dumps from the Arctic Shift download tool (one subreddit, posts + comments JSONL) are
also read, which covers posts that name a property only in the body or in comments.

Usage:
    python -m src.collectors.reddit_arcticshift --zip 78705                 # search + trees, then parse
    python -m src.collectors.reddit_arcticshift --subreddit UTAustin --max-properties 5
    python -m src.collectors.reddit_arcticshift --import-dump PATH [PATH ...]   # copy dump files in
    python -m src.collectors.reddit_arcticshift --parse-only

Raw cache (reruns skip what exists):
    data/raw/reddit/search/<subreddit>/<name>.json   all result pages of one title search
    data/raw/reddit/trees/<post_id>.json             comment tree of one post
    data/raw/reddit/dumps/*.jsonl                    bulk dumps (*_posts.jsonl / *_comments.jsonl)
parse() rebuilds reddit_posts / reddit_comments / reddit_mentions from the whole cache and writes
data/processed/reddit_mentions.csv for reading. Author / user fields are never stored.
"""
import argparse
import json
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

from src import config
from src.analysis.text import NON_PROPERTY, name_variants
from src.db.schema import connect

API = "https://arctic-shift.photon-reddit.com/api"
RAW = config.REDDIT_RAW_DIR
SEARCH_DIR, TREE_DIR, DUMP_DIR = RAW / "search", RAW / "trees", RAW / "dumps"
PAGE = 100
session = requests.Session()
session.headers["User-Agent"] = "austin-housing-research/0.1"

MARKET_FLAIRS = {"iso", "wts", "room available"}
MARKET_RE = re.compile(
    r"\bsub-?leas|\bsublet|lease (takeover|transfer|swap)|take over (my|a|the|our) lease|"
    r"\broom(mate)?s? (wanted|available|for rent)|\blooking for (a )?(room|roommate|roomie)|\bISO\b|\bWTS\b", re.I)


# ---------- names ----------

def search_names(name: str) -> list[str]:
    """Names to search / match for a property: its variants plus manual aliases, minus ambiguous words."""
    names = name_variants(name) + config.REDDIT_EXTRA_ALIASES.get(name, [])
    key = lambda n: re.sub(r"^the\s+", "", n.lower())
    return [n for n in dict.fromkeys(names) if key(n) not in config.REDDIT_AMBIGUOUS_NAMES]


def name_regex(name: str) -> str:
    """Multi-word names match in any case; a single-word name must start with a capital
    ('Riata' matches, 'riata' and 'works' do not), which cuts most common-word hits."""
    if len(re.sub(r"^the\s+", "", name, flags=re.I).split()) > 1:
        return rf"(?i:\b{re.escape(name)}\b)"
    word = re.sub(r"^the\s+", "", name, flags=re.I)
    return rf"\b{re.escape(word[0].upper() + word[1:])}\b"


def load_properties(zips: list[str] | None) -> pd.DataFrame:
    conn = connect()
    sql, params = "SELECT place_id, name, postal_code, review_count FROM properties", []
    if zips:
        sql += f" WHERE postal_code IN ({','.join('?' * len(zips))})"
        params = zips
    df = pd.read_sql_query(sql + " ORDER BY review_count DESC", conn, params=params)
    conn.close()
    return df[~df["name"].str.contains(NON_PROPERTY)].reset_index(drop=True)


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


# ---------- API ----------

def get(path: str, params: dict) -> list:
    """GET with retries; the server answers 'Timeout. Maybe slow down a bit' when busy."""
    for wait in (10, 30, 60, None):
        time.sleep(config.REDDIT_DELAY_SECONDS)
        try:
            r = session.get(f"{API}/{path}", params=params, timeout=90)
            body = r.json()
            if r.ok and body.get("error") is None:
                return body["data"]
            err = f"{r.status_code} {body.get('error')}"
        except (requests.RequestException, ValueError) as e:
            err = repr(e)
        if wait is None:
            raise RuntimeError(f"{path} {params}: {err}")
        print(f"    retry in {wait}s ({err})")
        time.sleep(wait)


def search_titles(subreddit: str, name: str) -> list[dict]:
    """All posts since REDDIT_START_DATE whose title matches `name` (paged by created_utc)."""
    after = int(datetime.fromisoformat(config.REDDIT_START_DATE).replace(tzinfo=timezone.utc).timestamp())
    posts: dict[str, dict] = {}
    while True:
        page = get("posts/search", {"subreddit": subreddit, "title": name, "after": after,
                                    "sort": "asc", "limit": PAGE})
        new = [p for p in page if p["id"] not in posts]
        posts.update((p["id"], p) for p in page)
        if len(page) < PAGE or not new:
            return list(posts.values())
        after = max(p["created_utc"] for p in page)


def fetch(zips: list[str] | None, subreddits: list[str], max_properties: int | None) -> None:
    props = load_properties(zips)
    if max_properties:
        props = props.head(max_properties)
    jobs = [(s, n) for _, p in props.iterrows() for n in search_names(p["name"]) for s in subreddits]
    jobs = list(dict.fromkeys(jobs))
    todo = [j for j in jobs if not (SEARCH_DIR / j[0] / f"{slug(j[1])}.json").exists()]
    print(f"{len(props)} properties, {len(jobs)} title searches ({len(todo)} not cached)")
    failed = 0
    for i, (sub, name) in enumerate(todo, 1):
        try:
            posts = search_titles(sub, name)
        except RuntimeError as e:
            failed += 1
            print(f"  [{i}/{len(todo)}] FAILED {e}")
            continue
        path = SEARCH_DIR / sub / f"{slug(name)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"subreddit": sub, "name": name, "posts": posts}), encoding="utf-8")
        hits = sum(title_has(p["title"], name) for p in posts)
        print(f"  [{i}/{len(todo)}] r/{sub} '{name}': {len(posts)} results, {hits} with the exact name")

    # Comment trees for posts whose title really contains a searched name.
    TREE_DIR.mkdir(parents=True, exist_ok=True)
    wanted = set()
    for f in SEARCH_DIR.glob("*/*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        wanted |= {p["id"] for p in d["posts"] if title_has(p["title"], d["name"]) and p.get("num_comments")}
    todo = sorted(p for p in wanted if not (TREE_DIR / f"{p}.json").exists())
    print(f"{len(wanted)} matching posts with comments, {len(todo)} trees to fetch")
    for i, pid in enumerate(todo, 1):
        try:
            tree = get("comments/tree", {"link_id": pid, "limit": 9999})
        except RuntimeError as e:
            failed += 1
            print(f"  tree {pid} FAILED {e}")
            continue
        (TREE_DIR / f"{pid}.json").write_text(json.dumps(tree), encoding="utf-8")
        if i % 25 == 0:
            print(f"  trees {i}/{len(todo)}")
    if failed:
        print(f"{failed} requests failed (not cached); rerun to retry them")


def title_has(title: str, name: str) -> bool:
    return re.search(name_regex(name), title or "") is not None


# ---------- parse ----------

def iso(ts) -> str | None:
    return datetime.fromtimestamp(int(ts), timezone.utc).isoformat() if ts else None


def clean(text: str | None) -> str | None:
    return None if text in (None, "", "[deleted]", "[removed]") else text


def post_row(p: dict, collector: str) -> tuple:
    flair = (p.get("link_flair_text") or "").strip() or None
    text = f"{p.get('title', '')} {p.get('selftext') or ''}"
    kind = "marketplace" if (flair or "").lower() in MARKET_FLAIRS or MARKET_RE.search(text) else "discussion"
    return (p["id"], p.get("subreddit"), p.get("title"), clean(p.get("selftext")), flair, kind,
            iso(p.get("created_utc")), p.get("num_comments"), p.get("score"),
            "https://www.reddit.com" + p["permalink"] if p.get("permalink") else None, collector)


def comment_row(c: dict) -> tuple | None:
    body = clean(c.get("body"))
    if body is None or not c.get("link_id"):
        return None
    return (c["id"], c["link_id"].removeprefix("t3_"), c.get("parent_id"), body,
            iso(c.get("created_utc")), c.get("score"))


def walk_tree(nodes: list):
    for n in nodes:
        if n.get("kind") != "t1":
            continue
        yield n["data"]
        replies = n["data"].get("replies")
        if isinstance(replies, dict):
            yield from walk_tree(replies["data"]["children"])


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def build_matcher(props: pd.DataFrame):
    by_name: dict[str, set[str]] = {}
    for _, p in props.iterrows():
        for n in search_names(p["name"]):
            by_name.setdefault(n, set()).add(p["place_id"])
    # One fast case-insensitive pass over all names (longest first), then each hit is
    # re-checked with its own case rule from name_regex().
    lower = {n.lower(): n for n in by_name}
    rx = re.compile(r"\b(" + "|".join(map(re.escape, sorted(lower, key=len, reverse=True))) + r")\b", re.I)
    exact = {n: re.compile(name_regex(n)) for n in by_name}

    def match(text: str | None) -> dict[str, str]:  # place_id -> matched name
        out = {}
        for m in rx.finditer(text or ""):
            name = lower[m.group(1).lower()]
            if exact[name].fullmatch(m.group(1)) or exact[name].fullmatch(re.sub(r"^the\s+", "", m.group(1), flags=re.I)):
                for pid in by_name[name]:
                    out.setdefault(pid, name)
        return out
    return match


def parse() -> None:
    posts: dict[str, tuple] = {}
    comments: dict[str, tuple] = {}
    for f in sorted(DUMP_DIR.glob("*_posts.jsonl")):
        for p in read_jsonl(f):
            posts[p["id"]] = post_row(p, "dump")
    for f in sorted(DUMP_DIR.glob("*_comments.jsonl")):
        for c in read_jsonl(f):
            if (row := comment_row(c)):
                comments[row[0]] = row
    for f in SEARCH_DIR.glob("*/*.json"):
        for p in json.loads(f.read_text(encoding="utf-8"))["posts"]:
            posts.setdefault(p["id"], post_row(p, "arctic_shift_api"))
    for f in TREE_DIR.glob("*.json"):
        for c in walk_tree(json.loads(f.read_text(encoding="utf-8"))):
            if (row := comment_row(c)):
                comments.setdefault(row[0], row)

    match = build_matcher(load_properties(None))
    mentions = []
    for p in posts.values():
        for pid, name in match(f"{p[2]}\n{p[3] or ''}").items():
            mentions.append(("post", p[0], p[0], pid, name))
    for c in comments.values():
        for pid, name in match(c[3]).items():
            mentions.append(("comment", c[0], c[1], pid, name))

    conn = connect()
    with conn:
        for t in ("reddit_mentions", "reddit_comments", "reddit_posts"):
            conn.execute(f"DELETE FROM {t}")
        conn.executemany("INSERT INTO reddit_posts VALUES (?,?,?,?,?,?,?,?,?,?,?)", posts.values())
        conn.executemany("INSERT INTO reddit_comments VALUES (?,?,?,?,?,?)", comments.values())
        conn.executemany("INSERT INTO reddit_mentions VALUES (?,?,?,?,?)", mentions)
    report(conn)
    conn.close()


def report(conn) -> None:
    q = lambda sql: pd.read_sql_query(sql, conn)
    print("\nposts by subreddit / kind:")
    print(q("SELECT subreddit, kind, COUNT(*) n, SUM(num_comments) comments FROM reddit_posts "
            "GROUP BY 1, 2 ORDER BY 1, 2").to_string(index=False))
    print(f"comments stored: {q('SELECT COUNT(*) n FROM reddit_comments').n[0]}")
    m = q("""
        SELECT pr.name AS property, pr.postal_code, m.matched_name, m.item_type, rp.subreddit, rp.kind,
               rp.title, COALESCE(c.body, rp.selftext) AS text, rp.created_at, rp.permalink
        FROM reddit_mentions m
        JOIN properties pr USING (place_id)
        JOIN reddit_posts rp ON rp.post_id = m.post_id
        LEFT JOIN reddit_comments c ON m.item_type = 'comment' AND c.comment_id = m.item_id
        ORDER BY pr.name, rp.created_at""")
    print(f"\nmentions: {len(m)} ({m['property'].nunique()} properties)")
    print(m.groupby(["kind", "item_type"]).size().to_string())
    disc = m[m["kind"] == "discussion"]
    print("\ntop properties in discussion posts / their comments:")
    print(disc["property"].value_counts().head(20).to_string())
    print("\nmatched names by frequency (check for false positives, add to REDDIT_AMBIGUOUS_NAMES):")
    print(m["matched_name"].str.lower().value_counts().head(25).to_string())
    path = config.DB_PATH.parent / "reddit_mentions.csv"
    m.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"-> {path}")


def import_dumps(paths: list[str]) -> None:
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    for p in paths:
        src = Path(p).expanduser()
        if not re.search(r"_(posts|comments)\.jsonl$", src.name):
            raise SystemExit(f"{src.name}: expected a *_posts.jsonl or *_comments.jsonl dump")
        shutil.copy2(src, DUMP_DIR / src.name)
        print(f"copied {src.name} -> {DUMP_DIR}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", action="append", dest="zips", help="only properties in this ZIP (repeatable)")
    ap.add_argument("--subreddit", action="append", dest="subreddits",
                    help=f"repeatable; default {', '.join(config.REDDIT_SUBREDDITS)}")
    ap.add_argument("--max-properties", type=int)
    ap.add_argument("--import-dump", nargs="+", metavar="PATH")
    ap.add_argument("--parse-only", action="store_true")
    args = ap.parse_args()
    if args.import_dump:
        import_dumps(args.import_dump)
    elif not args.parse_only:
        fetch(args.zips, args.subreddits or list(config.REDDIT_SUBREDDITS), args.max_properties)
    parse()
