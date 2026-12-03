# Running the agent (setup for teammates)

This gets you from a fresh clone to a working agent, and shows the Python interface a web UI should use.
You do not need the data-collection or training code, paid scraping keys or a GPU.

## 1. Get the code and the data

```bash
git clone https://github.com/Boyue-Yang/Austin-rental-agent.git
cd Austin-rental-agent
```

The data is not in git, so get these two items separately (shared through Google Drive). Put them at exactly these paths:

| What | Path in the project | Size |
|---|---|---|
| Database | `data/processed/austin_housing.db` | ~570 MB |
| Review search index (3 files) | `data/processed/index/` (`review_index.db`, `embeddings.npy`, `meta.json`) | ~410 MB |

Use a database copy from 2026-12-01 or later. Older copies have no `property_id` column, and the check script
(step 4) will report it.

## 2. Install

Python 3.10 or newer (3.12 tested). Use a virtual environment or conda env:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install torch --index-url https://download.pytorch.org/whl/cpu   # CPU build is enough
pip install -r requirements-agent.txt
```

On Windows, keep the project in a short path (e.g. `C:\code\Austin-rental-agent`). Under a long path, installing
torch fails with `OSError: [WinError 206]` (file name too long); the alternative is enabling long paths in Windows.

The first review search downloads the embedding model `BAAI/bge-base-en-v1.5` (~440 MB) from Hugging Face.
After that it loads from the local cache.

## 3. API key

Create a file named `.env` in the project root. It is ignored by git: never commit it, and never paste your key into chat
or code.

```
OPENAI_API_KEY=<your course key>
```

By default the agent calls `gpt-5-nano` through the course's Portkey gateway: base URL `https://api.portkey.ai/v1`,
model `@30875-fall26-openai/gpt-5-nano`. If your key needs a different model name or URL, add them to `.env`:

```
AGENT_MODEL=...
OPENAI_BASE_URL=...
```

A question costs about $0.001–0.002.

Backup LLM: DeepSeek, with your own key from platform.deepseek.com. Add it to `.env`:

```
DEEPSEEK_API_KEY=<your DeepSeek key>
# optional:
DEEPSEEK_MODEL=deepseek-v4-pro      # default; deepseek-flash is about 4x cheaper
AGENT_BACKEND=deepseek              # use DeepSeek first instead of the course key
AGENT_FALLBACK=0                    # do not switch LLMs automatically
```

With both keys set, the agent starts with the course key and switches to DeepSeek when the course key fails (spend
limit, outage); the conversation continues with its full context. `turn["model"]` says which LLM answered, and
`on_event` receives `{"type": "fallback", "from", "to", "error"}` when it switches.

Optional: `GOOGLE_MAPS_API_KEY` (Places API (New) enabled) lets "apartments near <any place>" questions locate
places such as "The Domain" or "Tesla Giga Texas". Without it, "near" works only for property names and UT campus
buildings. Lookups are cached in `data/raw/google/place_search/` and capped at 1,000 per month
(`PLACE_SEARCH_MONTHLY_CAP` in `src/config.py`; Google's free tier is 5,000).

## 4. Check the setup

```bash
python -m src.agent.check          # packages, .env, database, index, every tool, one tiny LLM call
python -m src.agent.check --ask    # plus one real agent question
```

Every line should say `OK`. A `FAIL` line includes a hint on how to fix it.

## 5. Chat in the terminal

```bash
python -m src.agent.chat                          # interactive: 'reset' = new conversation, 'exit' = quit
python -m src.agent.chat -v -q "Is The Castilian noisy?"   # one question; -v shows tool calls, tokens, cost
```

Every turn is logged to `data/processed/agent_logs/<session>.jsonl`.

## 6. Python interface for the web UI

```python
from src.agent.chat import Agent

agent = Agent()                      # one Agent = one conversation; keep one per user session
turn = agent.ask_turn("比较一下 Revolve 和 Medina Highlands",
                      on_event=lambda e: print(e))   # called while the turn runs
turn["answer"]        # markdown text, always in English
turn["property_ids"]  # properties this turn was about, e.g. ['P373', 'P400']: highlight these on the map
turn["tool_calls"]    # [{"tool", "arguments", "result"}], full tool results (tables, quotes, numbers)
turn["checks"]        # rule checks of the answer: [{"type", "severity", "detail"}], [] = nothing found
turn["cost_usd"], turn["seconds"], turn["tokens"]
agent.reset()         # start a new conversation
```

- **Progress events.** `on_event` receives `{"type": "tool_start", "tool": "compare_properties", "arguments": {...}}`
  and `{"type": "tool_end", "tool": ..., "error": None}`. Use them to show "searching..." while the user waits;
  a turn takes about 10–25 s.
- **Show tool output directly.** The small model sometimes paraphrases instead of quoting, so the UI should
  render tool results itself where possible:
  - the `compare_properties` result has a ready `table_markdown`, `key_differences` and `complaint_quotes`;
  - `research_property` has `main_complaints` and `main_praise`, each with dated quotes.
- **Property IDs.** `P001`–`P710` are stable. They are the `property_id` column of the `property_summary` table,
  which also has `name`, `lat`, `lng`, rents, commute minutes and ratings for the map:

```python
import sqlite3
from src import config
conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
rows = conn.execute("SELECT property_id, name, lat, lng, google_rating, rent_min_1b, walk_min_tower "
                    "FROM property_summary WHERE is_operational = 1 AND is_senior = 0").fetchall()
```

  Campus points (name, lat, lng) are in `config.CAMPUS_POINTS`. Places near a property are in the `nearby_pois`
  table (`place_id`, `category`, `name`, `lat`, `lng`, `rating`); join it to `property_summary` on `place_id`.
- **Tools without the LLM.** Every tool can be called without the LLM, for example to fill an info card when a
  map marker is clicked. This is free and fast:

```python
from src.agent.tools import call_tool
call_tool("get_property", {"property_id": "P400"})
```

More: the data dictionary is in [property_summary.md](property_summary.md), and the UI plan is in
[frontend_plan.md](frontend_plan.md).
