# Austin Rental Agent

An LLM agent that helps UT Austin students choose an apartment. Ask it things like
*"Compare Revolve, Fivetwo at Highland and Medina Highlands for a grad student living alone"*,
*"1-bedrooms under $1,400 within a 15-minute walk of campus, not noisy"* or
*"Do residents of The Castilian complain about bugs?"*. It answers from a database of about 710
apartment communities around campus: prices, fees, commute times, places nearby, and tens of thousands of
resident reviews labeled by a fine-tuned classifier.

> **Status: work in progress.** The data, the review classifier, the agent tools and a command-line chat are
> working. Next come a web demo (chat plus a map) and a systematic evaluation of the agent.

## What's in it

| Part | Contents |
|---|---|
| Properties | 710 apartment communities in 16 Austin ZIP codes. Found through Google Maps, then filtered and deduplicated. Senior (55+) and closed properties are flagged. |
| Reviews | 61k Google Maps reviews with text (2022 onward), 32k ApartmentRatings.com reviews and 8.5k apartments.com reviews |
| Prices and fees | apartments.com floor plans (6,231) and fee items, stored as dated snapshots. Prices per bed (student housing) are kept apart from prices per unit. |
| Commute | Minutes from every property to 7 campus points (UT Tower, EER, GDC, PCL, Dell Med, Moody, Law). Walking and cycling times come from the OpenStreetMap road network; transit times come from the Google Routes API (weekday, 8:30 departure). |
| Nearby | Google Places within 2 km of each property: Chinese restaurants, restaurants, groceries, cafes and entertainment, with ratings (42k places) |
| Review labels | Every English Google review gets a review type and the sentiment of 14 topics, labeled by a fine-tuned DeBERTa-v3 classifier |
| Review search | Hybrid retrieval (BM25 + `bge-base-en-v1.5` embeddings, fused with RRF) over 141k review chunks |

## Review classifier

Each review gets two kinds of labels:

- **Review type:** one of `lived_experience`, `prospective` (tour or application only), `staff_shoutout` or `generic`.
- **Topic sentiment:** for each of 14 topics, the review is not about it, positive about it, or negative about it.
  The topics are maintenance & repairs, unit facilities, elevators & access, pests & mold, noise, cleanliness,
  safety & security, parking, staff & management, leasing process, fees & deposit, amenities, unit & building,
  and location.

How it was trained:

- **Training labels:** about 15k reviews labeled by an LLM (Claude Haiku), with an independent blind audit by GPT.
- **Test set:** 400 reviews labeled by hand.
- **Model:** DeBERTa-v3-base with a shared encoder and two heads, one for review type and one for topic
  sentiment. Topic losses are class-weighted. Inputs go up to 512 tokens. Longer reviews are split into chunks of whole sentences, and each
  topic takes its sentiment from the chunks: negative if any chunk is negative, otherwise positive if any chunk is positive.

| Test set: 400 human-labeled reviews | Review type accuracy | Topic macro-F1 (pos/neg) | Topic F1, reviews > 256 tokens |
|---|---|---|---|
| TF-IDF baseline | – | 0.623 | – |
| DeBERTa v1 (256 tokens) | 0.902 | 0.770 | 0.621 |
| **DeBERTa v2 (512 tokens, weighted topic loss)** | 0.897 | **0.800** | **0.708** |
| Claude Haiku (the teacher) | – | 0.896 | – |

Topic macro-F1 is the mean F1 of the positive and negative classes over the 14 topics. All 56k English Google
reviews are labeled with v2.

Training code and the Colab notebook are in [`training/`](training/README.md).

## Agent

The agent is an LLM in a tool-calling loop; the model is `gpt-5-nano`, called through the OpenAI Responses API.
The business rules live in the tools, not in the prompt:

- senior and closed communities never appear in results;
- per-bed and per-unit prices are never mixed;
- `run_sql` is read-only and limited to a few tables.

The model's job is to pick tools, fill in their parameters and write the answer.

| Tool | Used for |
|---|---|
| `resolve_property` | Fuzzy matching of property names, including typos and partial names. Returns "ambiguous" so the agent can ask which property the user means. |
| `search_properties` | Filtered search: rent, bedrooms, commute mode and minutes, ZIP codes, amenities, topics to avoid, rating, year built. Returns the assumptions it made. |
| `get_property` | Everything about one property: floor plans, fees, commute to each campus point, topic shares |
| `research_property` | Pros and cons of one property: main complaints and praise with dated review quotes, and the rating trend |
| `get_review_evidence` | Recent reviews labeled negative or positive on one topic |
| `search_reviews` | Free-text search of reviews, for concerns more specific than a topic (e.g. "package theft") |
| `get_nearby` | Places nearby by category, distance and rating |
| `run_sql` | Read-only SQL for open statistics (averages by area, rankings) |

Each question costs about $0.002 with `gpt-5-nano`.

## Data pipeline

```
Google Maps search (Outscraper) ─► filter & dedupe ─► properties
Google Maps reviews (Apify) ─────────────────────────► reviews
ApartmentRatings.com (Playwright + Chrome) ──────────► reviews, ar_* tables
apartments.com (Apify) ──────────────────────────────► floor plans, fees, reviews
OpenStreetMap + Google Routes ───────────────────────► commute_times
Google Places (Nearby Search) ───────────────────────► nearby_pois
DeBERTa review classifier ───────────────────────────► review_labels, review_topics
                                     │
                                     ▼
             SQLite: data/processed/austin_housing.db
             property_summary (one wide row per property, rebuilt by a script)
             review search index: data/processed/index/
```

- **Raw responses are cached** under `data/raw/`. A rerun skips anything already fetched, so it is not billed twice.
- **Reviewer identity is never stored.** That means no names and no user IDs.
- **`data/` and `models/` are not part of this repository.** They are too large to check in.

## Setup

```bash
conda create -n aus_housing_agent python=3.12
conda activate aus_housing_agent
pip install torch --index-url https://download.pytorch.org/whl/cu126   # CUDA build; adjust to your system
pip install -r requirements.txt
python -m playwright install
```

Create a `.env` file in the project root. You only need the keys for the steps you run.

```
OPENAI_API_KEY=...        # the agent
OPENAI_BASE_URL=...       # optional: an OpenAI-compatible gateway
OUTSCRAPER_API_KEY=...    # property discovery
APIFY_API_TOKEN=...       # Google Maps and apartments.com reviews
GOOGLE_MAPS_API_KEY=...   # transit times and places nearby
```

## Usage

Run every command from the project root. Settings (ZIP codes, campus points, the model) are in `src/config.py`.

```bash
# Chat with the agent
python -m src.agent.chat                     # interactive
python -m src.agent.chat -v -q "Is The Castilian noisy?"   # one question, show tool calls and cost

# Rebuild the derived tables and the review index
python -m src.db.build_property_summary
python -m src.retrieval.build_index

# Label reviews with the classifier and evaluate it
python -m src.models.label_reviews --model-dir models/review_classifier_v2
python -m src.models.evaluate_classifier models/review_classifier_v2

# Commute times and places nearby (Google calls are cached; set a cost cap)
python -m src.geo.commute
python -m src.geo.transit_google
python -m src.geo.nearby_places --max-cost 5

# Tests
python -m unittest discover tests
```

<details>
<summary>Data collection commands (paid APIs; test small first and set a cost cap)</summary>

```bash
# Properties (Google Maps via Outscraper)
python -m src.collectors.outscraper_places
python -m src.collectors.outscraper_places --parse-only      # re-apply filters to the cached data

# Google Maps reviews (Apify)
python -m src.collectors.apify_reviews --max-places 3 --reviews-limit 50 --max-cost 0.5
python -m src.collectors.apify_reviews --zip 78705 --max-cost 8

# ApartmentRatings.com (uses a locally installed Chrome)
python -m src.collectors.apartmentratings_listings --configured-zips
python -m src.collectors.apartmentratings --zip 78705 --all-reviews

# apartments.com floor plans, fees and reviews (Apify)
python -m src.collectors.apartments_com --help
```

</details>

## Project layout

```
src/
  config.py        ZIP codes, filters, campus points, model and agent settings, paths
  collectors/      Outscraper, Apify, ApartmentRatings and apartments.com collectors
  db/              SQLite schema, review storage, property_summary builder
  analysis/        text cleaning, sampling, topic exploration, cross-site matching
  labeling/        gold-set annotation workbooks and label audits
  models/          review classifier: inference, labeling, evaluation
  retrieval/       review search index (BM25 + embeddings)
  geo/             commute times (OpenStreetMap, Google Routes) and places nearby (Google Places)
  agent/           tools, system prompt and chat loop
training/          classifier training script and Colab notebook
docs/              data dictionary (property_summary), annotation guideline, eval questions
tests/
```
