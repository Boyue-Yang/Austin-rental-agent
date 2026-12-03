"""Check that this machine can run the agent: packages, .env, database, review index, every tool, the LLM.

    python -m src.agent.check              # everything, including one tiny LLM call (well under $0.001)
    python -m src.agent.check --no-llm     # no API call
    python -m src.agent.check --ask        # also run one real agent question end to end (about $0.001)

Prints one line per check (OK / FAIL with a hint) and exits with status 1 if anything failed.
"""
import argparse
import importlib
import json
import os
import sys
import time

FAILED = []


def report(name: str, ok: bool, detail: str = "", hint: str = "") -> bool:
    print(f"[{'OK' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""), flush=True)
    if not ok:
        FAILED.append(name)
        if hint:
            print(f"       -> {hint}", flush=True)
    return ok


def check_packages() -> bool:
    ok = report("python", sys.version_info >= (3, 10), sys.version.split()[0], "use Python 3.10 or newer (3.12 tested)")
    for name in ("openai", "dotenv", "numpy", "pandas", "torch", "sentence_transformers"):
        try:
            mod = importlib.import_module(name)
            report(f"package {name}", True, getattr(mod, "__version__", ""))
        except ImportError as e:
            ok = report(f"package {name}", False, str(e), "pip install -r requirements-agent.txt")
    return ok


def check_env() -> None:
    from src import config
    keys = {k: bool(os.getenv(k)) for k in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY")}
    report(".env LLM key", any(keys.values()), ", ".join(f"{k} {'set' if v else 'missing'}" for k, v in keys.items()),
           f"create {config.ROOT / '.env'} with a line OPENAI_API_KEY=<course key> and/or DEEPSEEK_API_KEY=<key>")
    print(f"       first LLM: {config.AGENT_BACKEND}; fallback {'on' if config.AGENT_FALLBACK else 'off'}")
    print(f"       openai: {config.AGENT_BASE_URL}, {config.AGENT_MODEL}; deepseek: {config.DEEPSEEK_BASE_URL}, "
          f"{config.DEEPSEEK_MODEL}")


def check_database() -> bool:
    import sqlite3
    from src import config
    if not report("database file", config.DB_PATH.exists(), str(config.DB_PATH),
                  "copy austin_housing.db (shared separately, not in git) to data/processed/"):
        return False
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
    need = {"property_summary", "commute_times", "nearby_pois", "reviews", "review_labels", "review_topics",
            "ac_floor_plans", "ac_fees"}
    ok = report("database tables", need <= tables, "missing: " + ", ".join(sorted(need - tables)) if need - tables
                else f"{len(need)} needed tables present", "the database copy is old or incomplete: get the latest")
    if ok:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(property_summary)")}
        n = conn.execute("SELECT COUNT(*) FROM property_summary").fetchone()[0]
        ok = report("property_summary", "property_id" in cols and n == 710, f"{n} rows",
                    "old database (no property_id column): get the copy from 2026-12-01 or later, or run "
                    "python -m src.db.build_property_summary")
        labels = conn.execute("SELECT COUNT(*) FROM review_labels WHERE model_version = ?",
                              (config.REVIEW_MODEL_VERSION,)).fetchone()[0]
        ok &= report("review labels", labels > 50000, f"{labels:,} reviews labeled by {config.REVIEW_MODEL_VERSION}")
    conn.close()
    return ok


def check_index() -> bool:
    from src.retrieval.build_index import EMB_PATH, INDEX_DB
    return report("review search index", INDEX_DB.exists() and EMB_PATH.exists(), str(INDEX_DB.parent),
                  "copy the folder data/processed/index/ (shared separately, not in git)")


def check_tools(with_search: bool) -> None:
    from src.agent.tools import call_tool
    pid = call_tool("resolve_property", {"name": "Medina Highlands"}).get("candidates", [{}])[0].get("id")
    cases = [("resolve_property", {"name": "Medina Highlands"}),
             ("search_properties", {"max_rent": 1500, "bedrooms": ["1b"], "per_bed": "exclude", "limit": 3}),
             ("get_property", {"property_id": pid}),
             ("research_property", {"property_id": pid}),
             ("compare_properties", {"property_ids": [pid, "Revolve"]}),
             ("get_review_evidence", {"property_id": pid, "topic": "noise"}),
             ("get_nearby", {"property_id": pid, "category": "grocery"}),
             ("run_sql", {"sql": "SELECT COUNT(*) AS n FROM property_summary WHERE is_senior = 0"})]
    if with_search:
        cases.append(("search_reviews", {"query": "package theft", "property_ids": [pid], "k": 2}))
    for name, args in cases:
        t = time.time()
        r = call_tool(name, args)
        err = r.get("error") if isinstance(r, dict) else None
        detail = f"{len(json.dumps(r, default=str))} chars, {time.time() - t:.1f}s" if not err else str(err)[:200]
        hint = ("the first call downloads the embedding model BAAI/bge-base-en-v1.5 (~440 MB) from Hugging Face: "
                "check the internet connection" if name == "search_reviews" else "")
        report(f"tool {name}", not err, detail, hint)


def check_llm() -> None:
    """One tiny call per configured LLM, with the real system prompt and tools (well under $0.001 each)."""
    from src.agent.chat import BACKENDS
    for name, (cls, key) in BACKENDS.items():
        if not os.getenv(key):
            continue
        try:
            b = cls()
            s = b.step([{"role": "user", "content": "Reply with the single word OK."}], allow_tools=False)
            report(f"LLM call {name} ({b.model})", bool(s.text), repr((s.text or "").strip()[:40]))
        except Exception as e:  # noqa: BLE001
            report(f"LLM call {name}", False, f"{type(e).__name__}: {str(e)[:300]}",
                   "401 = wrong key; 404 / model errors = wrong model name or base URL; 429 = rate or spend limit "
                   "(the agent then falls back to the other LLM if it has a key)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-llm", action="store_true", help="skip the API call")
    ap.add_argument("--ask", action="store_true", help="also run one real agent question")
    a = ap.parse_args()
    if not check_packages():
        sys.exit(1)
    check_env()
    db_ok = check_database()
    index_ok = check_index()
    if db_ok:
        check_tools(with_search=index_ok)
    if not a.no_llm:
        check_llm()
    if a.ask and not FAILED:
        from src.agent.chat import Agent
        turn = Agent().ask_turn("Compare Revolve and Medina Highlands for one person.",
                                on_event=lambda e: e["type"] == "tool_start" and print(f"       -> {e['tool']}"))
        report("agent question", bool(turn["answer"]) and bool(turn["tool_calls"]),
               f"{len(turn['tool_calls'])} tool calls, ${turn['cost_usd']:.4f}, {turn['seconds']}s, "
               f"properties {turn['property_ids']}")
    print("\nAll checks passed." if not FAILED else f"\n{len(FAILED)} check(s) failed: {', '.join(FAILED)}")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
