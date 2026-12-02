# Deploying the website

Two parts, both free:

| Part | Where | What it serves |
|---|---|---|
| Website (map, cards, compare, routes) | Vercel, from `site/web` | static files only, loads instantly |
| Agent API (`site/server.py` + `src/agent`) | Hugging Face Space (Docker) | `/api/*`: details, evidence, compare, ask |

The database and review index (about 1 GB, scraped reviews) go to a **private** Hugging Face dataset.
The Space downloads them when it starts, so they are never public.

## 1. Before deploying

From the `Austin_housing` folder, refresh the static data the site ships with:

```
python site/export_data.py          # site/web/public/data/places.json
python site/build_routes.py         # site/web/public/routes/*.json (walk/bike lines, ~1 min, ~4 GB RAM)
```

## 2. Backend on Hugging Face

1. Make a Hugging Face account and a write token (Settings > Access Tokens), then `huggingface-cli login`.
2. `bash site/deploy/make_space.sh <your-hf-username>`
   This uploads the data to `<you>/austin-rental-data` (private) and the code to the Space `<you>/austin-rental-insight`.
3. In the Space settings add:
   - secrets: `OPENAI_API_KEY`, `HF_TOKEN` (a read token)
   - variables: `DATA_REPO=<you>/austin-rental-data`, `ALLOWED_ORIGINS=https://<your-site>.vercel.app`
4. Wait for the build (about 10 min the first time), then open `https://<you>-austin-rental-insight.hf.space/api/health`.
   It should say `{"agent": true, ...}`.

Free Spaces sleep after 48 hours without visits; the first request then takes a minute or two.
Paid questions are capped: 20 per visitor per hour and 500 per day (`ASK_LIMIT_HOUR`, `ASK_LIMIT_DAY`).

## 3. Website on Vercel

1. Push the `website` branch (with `site/`, including `public/data` and `public/routes`) to GitHub.
2. On vercel.com: Add New > Project > import the repo, choose the `website` branch.
   - Root Directory: `site/web` (framework Vite is detected; `vercel.json` sets the rest)
   - Environment variable: `VITE_API_BASE=https://<you>-austin-rental-insight.hf.space`
3. Deploy. Every later push to the branch redeploys in about a minute.

## Running it locally

```
conda activate aus_housing_agent
python site/server.py               # http://127.0.0.1:8770, serves site/web/dist and the API
```
After changing the frontend: `cd site/web && npm install && npm run build`.
