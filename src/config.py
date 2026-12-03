import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

RAW_DIR = ROOT / "data" / "raw" / "outscraper"
DB_PATH = ROOT / "data" / "processed" / "austin_housing.db"

OUTSCRAPER_API_KEY = os.getenv("OUTSCRAPER_API_KEY", "")
APIFY_API_TOKEN = os.getenv("APIFY_API_TOKEN", "")
APIFY_RAW_DIR = ROOT / "data" / "raw" / "apify"

# ApartmentRatings.com: raw __NEXT_DATA__ cache and persistent Chrome profile (keeps cookies between runs).
AR_RAW_DIR = ROOT / "data" / "raw" / "apartmentratings"
AR_PROFILE_DIR = ROOT / "data" / ".ar_chrome_profile"
AR_DELAY_SECONDS = (4, 9)  # random pause between page loads
AR_MIN_REVIEWS = 5  # Skip only the AR contribution; retain the Google property/reviews.
# User-selected ZIP codes for the full ApartmentRatings collection.
AR_ZIP_CODES = (
    "78701", "78702", "78703", "78704", "78705", "78712",
    "78721", "78722", "78723", "78731", "78741", "78751", "78752",
    "78756", "78757", "78758", "78759",
)

# Reddit via the Arctic Shift archive API (free, no key). Raw JSON cache + bulk dumps under REDDIT_RAW_DIR.
REDDIT_RAW_DIR = ROOT / "data" / "raw" / "reddit"
REDDIT_SUBREDDITS = ("UTAustin", "askaustin", "AustinHousing")
REDDIT_START_DATE = "2022-01-01"
REDDIT_DELAY_SECONDS = 1.5  # pause between API requests (shared community service)
# Property names (leading "The" ignored) that are ordinary words or place names: never searched or matched.
# Single-word names not listed here must also be capitalized in the text to match.
REDDIT_AMBIGUOUS_NAMES = {
    "standard", "social", "block", "ridge", "court", "green", "pearl", "domain", "mueller", "travis",
    "burnet", "magnolia", "brentwood", "crestview", "hyde park", "west campus", "downtown", "riverside",
    "zilker", "highland", "tradition", "legacy", "vintage", "ruckus", "union", "ballpark", "lamar",
    "guadalupe", "rio", "nine", "quarters", "villas", "lofts", "flats", "station", "commons", "park",
    "works", "tower", "tree", "mark", "rail", "capitol", "anderson", "triangle", "independent", "crescent",
    "shoal", "saltillo", "barton hills", "bouldin creek", "walnut creek", "town lake", "east riverside",
    "north loop", "south congress", "east austin", "south lamar", "north lamar", "great hills", "mopac",
    "bouldin", "colorado", "brodie", "waller", "bowie", "rosedale", "lantana", "seaholm", "paseo",
}
# Extra names people use on Reddit, keyed by the exact Google property name. Fill in as you find them.
REDDIT_EXTRA_ALIASES: dict[str, list[str]] = {}

# Search queries for seeding the property list. Outscraper's Google Maps search
# caps results per query, so many neighborhood-specific queries are used and
# results are deduplicated by place_id.
SEARCH_QUERIES = [
    "apartments near University of Texas at Austin, Austin, TX",
    "apartments West Campus, Austin, TX",
    "student housing West Campus, Austin, TX",
    "apartments North Campus, Austin, TX",
    "apartments Hyde Park, Austin, TX",
    "apartments Highland, Austin, TX",
    "apartments Crestview, Austin, TX",
    "apartments Mueller, Austin, TX",
    "apartments Hancock, Austin, TX",
    "apartments Windsor Park, Austin, TX",
    "apartments Brentwood, Austin, TX",
    "apartments Zilker, Austin, TX",
    "apartments East Austin, Austin, TX",
    "apartments Cherrywood, Austin, TX",
    "apartment complex 78701",
    "apartment complex 78702",
    "apartment complex 78703",
    "apartment complex 78704",
    "apartment complex 78705",
    "apartment complex 78712",
    "apartment complex 78721",
    "apartment complex 78722",
    "apartment complex 78723",
    "apartment complex 78731",
    "apartment complex 78741",
    "apartment complex 78751",
    "apartment complex 78752",
    "apartment complex 78756",
    "apartment complex 78757",
    "apartment complex 78758",
    "apartment complex 78759"
]
SEARCH_LIMIT_PER_QUERY = 500

# Post-filters applied at parse time (raw JSON is cached, so changing these is free).
STATE, CITY = "TX", "Austin"  # drop results outside this city (zip-only queries can leak other states)
MIN_REVIEWS = 10
ONLY_WITH_WEBSITE = True
# Not rental properties: removed from `properties` (2026-11-28, user decision). Apartment locators are
# matched by name (src.analysis.text.NON_PROPERTY); company-wide leasing offices are listed here by place_id.
EXCLUDED_PLACE_IDS = {
    "ChIJLYLu93e1RIYRQbRxvDyJMG0": "American Campus Leasing Center (company leasing office inside The Castilian)",
}

# Apify review scraping: only reviews newer than this (UTC, requires 'newest' sort), capped per place.
REVIEWS_START_DATE = "2022-01-01"
REVIEWS_LIMIT_PER_PLACE = 500

# Keep only places whose Google category looks like a rental property.
KEEP_CATEGORY_KEYWORDS = ("apartment", "student housing", "housing complex", "residential", "condominium")

# property_summary (src/db/build_property_summary.py)
UT_TOWER = (30.28620, -97.73938)  # UT Main Building / Tower: reference point for straight-line distance
REVIEW_MODEL_VERSION = "review_classifier_v2"  # review_topics rows used for topic rates
# Senior communities without an apartments.com senior flag are caught by name.
SENIOR_NAME_PATTERN = r"\b(55\s*\+|60\s*\+|62\s*\+|senior|active adult)"

# Commute (src/geo/commute.py). Campus destinations, coordinates checked with OSM Nominatim on 2026-12-01.
CAMPUS_POINTS = {
    "tower": ("UT Tower / Main Building", 30.28627, -97.73937),
    "engineering": ("Engineering Education and Research Center (EER)", 30.28825, -97.73534),
    "gdc": ("Gates Dell Complex (Computer Science)", 30.28623, -97.73658),
    "pcl": ("Perry-Castaneda Library (PCL)", 30.28276, -97.73821),
    "dell_med": ("Dell Medical School (Health Learning Building)", 30.27549, -97.73330),
    "moody": ("Moody College of Communication (2504 Whitis Ave)", 30.28916, -97.74080),
    "law": ("School of Law (Townes Hall)", 30.28854, -97.73080),
}
# "Near <place>" searches of the agent (src.agent.tools.locate_place): Google Places Text Search for places that are
# neither a property nor a campus point. Text Search Pro: 5,000 free per month, then about $32 per 1,000; the cap
# stops paid lookups well inside the free tier (cached queries do not count). Results outside AUSTIN_BOUNDS are refused.
PLACE_SEARCH_DIR = ROOT / "data" / "raw" / "google" / "place_search"
PLACE_SEARCH_MONTHLY_CAP = 1000
AUSTIN_BOUNDS = ((30.05, -98.05), (30.65, -97.45))  # (south, west), (north, east)
NEAR_DEFAULT_KM = 2.0
WALK_SPEED_KMH = 4.8   # about 3 mph; waiting at lights not included
BIKE_SPEED_KMH = 16.0  # about 10 mph; hills not included
OSM_DIR = ROOT / "data" / "raw" / "osm"
TRANSIT_DEPARTURE = "08:30"  # weekday morning departure for Google transit times (America/Chicago)

# Nearby places (src/geo/nearby_places.py, Google Places API (New) Nearby Search). Each category is one request
# per property: up to 20 places within NEARBY_RADIUS_M, nearest first.
NEARBY_RADIUS_M = 2000
# filter "primary": match the place's primary type (precise); "any": match any of its types (also finds e.g. a
# "Pan Asian" restaurant tagged chinese_restaurant as a secondary type, but lets in places like McDonald's as cafe).
NEARBY_CATEGORIES = {
    "chinese_restaurant": ("any", ["chinese_restaurant"]),
    "restaurant": ("primary", ["restaurant", "american_restaurant", "mexican_restaurant", "chinese_restaurant",
                               "japanese_restaurant", "korean_restaurant", "thai_restaurant", "vietnamese_restaurant",
                               "indian_restaurant", "italian_restaurant", "pizza_restaurant", "sushi_restaurant",
                               "ramen_restaurant", "asian_restaurant", "hamburger_restaurant", "sandwich_shop",
                               "fast_food_restaurant", "barbecue_restaurant", "seafood_restaurant",
                               "mediterranean_restaurant", "breakfast_restaurant", "brunch_restaurant"]),
    "grocery": ("primary", ["supermarket", "grocery_store", "asian_grocery_store"]),
    "cafe": ("primary", ["cafe", "coffee_shop"]),
    "entertainment": ("primary", ["bar", "movie_theater", "night_club"]),
}

# Agent LLM (src/agent/chat.py): the course key goes through the Portkey gateway. In .env: OPENAI_API_KEY (required);
# OPENAI_BASE_URL and AGENT_MODEL override the defaults below (e.g. a plain OpenAI key: OPENAI_BASE_URL=
# https://api.openai.com/v1, AGENT_MODEL=gpt-5-nano). Prices in USD per 1M tokens (input, cached input, output), for
# the running cost display only; check them on the OpenAI pricing page.
AGENT_BASE_URL = os.getenv("OPENAI_BASE_URL") or "https://api.portkey.ai/v1"
AGENT_MODEL = os.getenv("AGENT_MODEL") or "@30875-fall26-openai/gpt-5-nano"
# Backup LLM: DeepSeek (own key DEEPSEEK_API_KEY, Chat Completions API). AGENT_BACKEND picks the first backend
# (openai = the course key through Portkey); with AGENT_FALLBACK on, the agent switches to the other configured backend
# when the first one fails (spend limit 429, outage, wrong key) and stays on it for the rest of the conversation.
AGENT_BACKEND = os.getenv("AGENT_BACKEND") or "openai"  # openai | deepseek
AGENT_FALLBACK = os.getenv("AGENT_FALLBACK", "1") != "0"
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com"
DEEPSEEK_MODELS = ["deepseek-v4-pro", "deepseek-flash"]  # v4-pro: stronger, about 4x the price of flash
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL") or DEEPSEEK_MODELS[0]
DEEPSEEK_THINKING = os.getenv("DEEPSEEK_THINKING", "0") == "1"  # off: faster and cheaper for this tool-calling agent
# USD per 1M tokens: (input, cached input, output). DeepSeek: peak prices from api-docs.deepseek.com 2026-12-03
# (off-peak is half), so the shown cost is an upper bound.
AGENT_PRICES = {"gpt-5-nano": (0.05, 0.005, 0.40), "deepseek-flash": (0.30, 0.006, 1.20),
                "deepseek-v4-pro": (1.32, 0.044, 3.96)}
AGENT_MAX_STEPS = 10
AGENT_TIMEOUT_S = 90  # one LLM call; a hung call then counts as an outage (fallback) instead of waiting minutes
