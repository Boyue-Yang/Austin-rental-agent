"""SQLite schema and lossless migration to a shared, multi-source reviews table."""
import sqlite3
from datetime import datetime, timezone

from src.config import DB_PATH

BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS properties (
    place_id     TEXT PRIMARY KEY,
    name         TEXT,
    address      TEXT,
    postal_code  TEXT,
    lat          REAL,
    lng          REAL,
    category     TEXT,
    subtypes     TEXT,
    rating       REAL,
    review_count INTEGER,
    reviews_per_score TEXT,  -- JSON {"1":n,...,"5":n}: full rating histogram, incl. text-less reviews
    website      TEXT,
    phone        TEXT,
    status       TEXT,
    source_query TEXT
);

CREATE TABLE IF NOT EXISTS ar_properties (
    complex_id   TEXT PRIMARY KEY,
    url          TEXT,
    name         TEXT,
    address      TEXT,
    postal_code  TEXT,       -- ZIP from the property address, falling back to discovery ZIP
    lat          REAL,
    lng          REAL,
    management   TEXT,
    review_total INTEGER,    -- totalHits of searchReviewsV4
    avg_ratings  TEXT,       -- JSON from getAverageRatings
    fees         TEXT,       -- JSON from getComplexFees
    info         TEXT,       -- raw getComplexInfo JSON (field names not fully mapped yet)
    place_id     TEXT        -- matched Google properties.place_id (filled later)
);

CREATE TABLE IF NOT EXISTS ar_floor_plans (
    complex_id   TEXT NOT NULL REFERENCES ar_properties(complex_id),
    name         TEXT,
    bedrooms     REAL,
    bathrooms    REAL,
    sqft_min     INTEGER,
    sqft_max     INTEGER,
    rent_min     REAL,
    rent_max     REAL,
    deposit      REAL,
    units_available INTEGER,
    fetched_at   TEXT,       -- mtime of the cached raw page (prices are snapshots)
    PRIMARY KEY (complex_id, name, fetched_at)
);
"""

# apartments.com (Apify pro100chok/apartments-scraper-usage), whole-community pages only.
# Rebuilt from the raw cache by apartments_com.parse(); floor plans and fees keep one row set per snapshot date,
# so later refetches add a price history. Single-unit / condo-owner listings are not stored.
BASE_SCHEMA += """
CREATE TABLE IF NOT EXISTS ac_links (
    place_id        TEXT NOT NULL REFERENCES properties(place_id),
    listing_id      TEXT NOT NULL,
    match_status    TEXT,     -- auto_strong (address/name + coordinates) / manual (checked by hand)
    name_similarity REAL,
    distance_m      REAL,
    PRIMARY KEY (place_id, listing_id)
);
CREATE TABLE IF NOT EXISTS ac_properties (
    listing_id      TEXT PRIMARY KEY,
    url             TEXT,
    name            TEXT,
    address         TEXT,
    postal_code     TEXT,
    lat             REAL,
    lng             REAL,
    property_type   TEXT,
    management_company TEXT,
    year_built      INTEGER,
    total_units     INTEGER,
    stories         INTEGER,
    price_min       REAL,
    price_max       REAL,
    specialties     TEXT,     -- meta.listingSpecialties, e.g. "Student", "Senior, IncomeRestriction"
    is_student      INTEGER,
    is_income_restricted INTEGER,
    is_senior       INTEGER,
    is_short_term   INTEGER,
    has_rent_specials INTEGER,
    lease_terms     TEXT,
    walk_score      INTEGER,
    transit_score   INTEGER,
    bike_score      INTEGER,
    sound_score     INTEGER,
    ut_mode         TEXT,     -- apartments.com's own estimate to UT (Drive / Walk); reference only
    ut_duration_min INTEGER,
    ut_distance_mi  REAL,
    required_monthly_fees REAL,  -- sum of fixed required monthly fees (usage-based "Varies" excluded)
    amenities       TEXT,     -- JSON {section: [items]}
    nearby          TEXT,     -- JSON: transportation + points of interest
    is_stale        INTEGER,  -- historical / archived page (name marked Historical, (Past), "Z -", "X...")
    rating          REAL,
    rating_count    INTEGER,
    fetched_at      TEXT
);
CREATE TABLE IF NOT EXISTS ac_floor_plans (
    listing_id      TEXT NOT NULL REFERENCES ac_properties(listing_id),
    model_key       TEXT NOT NULL,
    snapshot_date   TEXT NOT NULL,
    plan_name       TEXT,
    beds            REAL,     -- 0 = studio
    baths           REAL,
    sqft_min        INTEGER,
    sqft_max        INTEGER,
    rent_min        REAL,     -- NULL when the page shows no price
    rent_max        REAL,
    available_units INTEGER,
    available_date  TEXT,
    lease_term_min  INTEGER,
    lease_term_max  INTEGER,
    PRIMARY KEY (listing_id, model_key, snapshot_date)
);
CREATE TABLE IF NOT EXISTS ac_fees (
    listing_id      TEXT NOT NULL REFERENCES ac_properties(listing_id),
    snapshot_date   TEXT NOT NULL,
    category        TEXT,     -- required / pet / parking / storage / situational / personalizedAddOns
    fee_group       TEXT,
    name            TEXT,
    amount_text     TEXT,     -- as shown, e.g. "$18 / mo", "Varies / mo"
    amount_min      REAL,
    amount_max      REAL,
    period          TEXT,     -- mo / yr / qtr / occurrence / once; NULL if unknown
    estimate        REAL,     -- "Estimated cost is $X" from the note (usage-based utilities)
    note            TEXT
);
CREATE INDEX IF NOT EXISTS idx_ac_links_listing ON ac_links(listing_id);
CREATE INDEX IF NOT EXISTS idx_ac_fees_listing ON ac_fees(listing_id, snapshot_date);
"""

# Review classifier output (src.models.label_reviews, model review_classifier_v1, label schema v1.2).
BASE_SCHEMA += """
CREATE TABLE IF NOT EXISTS review_labels (
    source            TEXT NOT NULL,
    review_id         TEXT NOT NULL,
    review_type       TEXT,     -- lived_experience / prospective / staff_shoutout / generic
    p_lived_experience REAL,
    p_prospective     REAL,
    p_staff_shoutout  REAL,
    p_generic         REAL,
    model_version     TEXT NOT NULL,
    PRIMARY KEY (source, review_id, model_version)
);
CREATE TABLE IF NOT EXISTS review_topics (
    source        TEXT NOT NULL,
    review_id     TEXT NOT NULL,
    topic         TEXT NOT NULL,
    label         TEXT,         -- none / pos / neg, after thresholds and type consistency rules
    p_none        REAL,
    p_pos         REAL,
    p_neg         REAL,
    model_version TEXT NOT NULL,
    PRIMARY KEY (source, review_id, topic, model_version)
);
"""

# Travel time from each property to campus destinations (config.CAMPUS_POINTS). walk / bike from the OSM street
# network (src.geo.commute, offline shortest paths); transit from the Google Routes API.
BASE_SCHEMA += """
CREATE TABLE IF NOT EXISTS commute_times (
    place_id     TEXT NOT NULL,
    destination  TEXT NOT NULL,   -- key of config.CAMPUS_POINTS
    mode         TEXT NOT NULL,   -- walk / bike / transit
    distance_m   REAL,
    minutes      REAL,
    source       TEXT,            -- osm / google_routes
    detail       TEXT,            -- e.g. transit lines, departure time (JSON)
    computed_at  TEXT,
    PRIMARY KEY (place_id, destination, mode)
);
"""

# Places near each property (Google Places API (New) Nearby Search, src.geo.nearby_places): up to 20 per category
# within config.NEARBY_RADIUS_M, nearest first. A category with 20 rows may have more places.
BASE_SCHEMA += """
CREATE TABLE IF NOT EXISTS nearby_pois (
    place_id          TEXT NOT NULL,   -- the property
    category          TEXT NOT NULL,   -- key of config.NEARBY_CATEGORIES
    poi_id            TEXT NOT NULL,   -- Google place ID of the nearby place
    name              TEXT,
    primary_type      TEXT,
    address           TEXT,
    lat               REAL,
    lng               REAL,
    distance_m        REAL,            -- straight line from the property
    rating            REAL,
    user_rating_count INTEGER,
    price_level       TEXT,
    business_status   TEXT,
    maps_uri          TEXT,
    fetched_at        TEXT,
    PRIMARY KEY (place_id, category, poi_id)
);
"""

# Per property and topic: share of lived-experience reviews that are positive / negative about it.
TOPIC_SUMMARY_VIEW = """
CREATE VIEW IF NOT EXISTS property_topic_summary AS
SELECT d.canonical_place_id AS place_id, d.property_name, d.postal_code, t.topic, t.model_version,
       COUNT(*) AS n_lived_reviews,
       SUM(t.label = 'pos') AS n_pos, SUM(t.label = 'neg') AS n_neg,
       ROUND(AVG(t.label = 'pos'), 3) AS share_pos,
       ROUND(AVG(t.label = 'neg'), 3) AS share_neg
FROM review_topics t
JOIN review_labels l ON l.source = t.source AND l.review_id = t.review_id AND l.model_version = t.model_version
JOIN review_dataset d ON d.source = t.source AND d.review_id = t.review_id
WHERE l.review_type = 'lived_experience'
GROUP BY d.canonical_place_id, t.topic, t.model_version
"""

# Reddit (Arctic Shift API + bulk dumps). Rebuilt from the raw cache by reddit_arcticshift.parse().
# No author / user fields are stored.
BASE_SCHEMA += """
CREATE TABLE IF NOT EXISTS reddit_posts (
    post_id      TEXT PRIMARY KEY,
    subreddit    TEXT,
    title        TEXT,
    selftext     TEXT,
    flair        TEXT,
    kind         TEXT,     -- marketplace (sublease / ISO / room ads) or discussion
    created_at   TEXT,
    num_comments INTEGER,
    score        INTEGER,
    permalink    TEXT,
    collector    TEXT      -- arctic_shift_api / dump
);
CREATE TABLE IF NOT EXISTS reddit_comments (
    comment_id TEXT PRIMARY KEY,
    post_id    TEXT,
    parent_id  TEXT,       -- t3_<post> for top-level comments, t1_<comment> for replies
    body       TEXT,
    created_at TEXT,
    score      INTEGER
);
CREATE TABLE IF NOT EXISTS reddit_mentions (
    item_type    TEXT,     -- post / comment
    item_id      TEXT,
    post_id      TEXT,
    place_id     TEXT REFERENCES properties(place_id),
    matched_name TEXT,
    PRIMARY KEY (item_type, item_id, place_id)
);
CREATE INDEX IF NOT EXISTS idx_reddit_comments_post ON reddit_comments(post_id);
CREATE INDEX IF NOT EXISTS idx_reddit_mentions_place ON reddit_mentions(place_id);
"""

REVIEW_TABLE = """
CREATE TABLE IF NOT EXISTS reviews (
    review_id      TEXT NOT NULL,
    source         TEXT NOT NULL CHECK (length(source) > 0),
    collector      TEXT,
    place_id       TEXT REFERENCES properties(place_id),
    complex_id     TEXT REFERENCES ar_properties(complex_id),
    rating         REAL,
    text           TEXT,
    posted_at      TEXT,
    updated_at     TEXT,
    owner_reply    TEXT,
    likes          INTEGER,
    language       TEXT,
    title          TEXT,
    aspect_ratings TEXT,
    reviewer_type  TEXT,
    begin_year     INTEGER,
    end_year       INTEGER,
    incentivized   INTEGER,
    source_url     TEXT,
    PRIMARY KEY (source, review_id),
    CHECK (source <> 'google_maps' OR place_id IS NOT NULL),
    CHECK (source <> 'apartmentratings' OR complex_id IS NOT NULL)
)
"""

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_reviews_place ON reviews(place_id)",
    "CREATE INDEX IF NOT EXISTS idx_reviews_complex ON reviews(complex_id)",
)

# Both sources remain visible even when an ApartmentRatings property has not yet
# been matched to a Google place. Never infer that match from the property name.
DATASET_VIEW = """
CREATE VIEW IF NOT EXISTS review_dataset AS
SELECT r.*,
       COALESCE(p.name, a.name) AS property_name,
       COALESCE(p.address, a.address) AS property_address,
       COALESCE(p.postal_code, a.postal_code) AS postal_code,
       COALESCE(r.place_id, a.place_id) AS canonical_place_id
FROM reviews r
LEFT JOIN ar_properties a ON a.complex_id = r.complex_id
LEFT JOIN properties p ON p.place_id = COALESCE(r.place_id, a.place_id)
"""

# Read compatibility only: ApartmentRatings comments are stored in reviews.
AR_REVIEW_VIEW = """
CREATE VIEW IF NOT EXISTS ar_reviews AS
SELECT review_id, complex_id, rating, aspect_ratings, title, text, owner_reply,
       reviewer_type, begin_year, end_year, incentivized, posted_at, updated_at
FROM reviews WHERE source = 'apartmentratings'
"""

MATCHED_REVIEW_VIEW = """
CREATE VIEW IF NOT EXISTS reviews_2022_matched AS
SELECT d.*
FROM properties p
JOIN review_dataset d ON d.place_id=p.place_id
WHERE julianday(d.posted_at)>=julianday('2022-01-01')
"""

SCHEMA = BASE_SCHEMA + REVIEW_TABLE + ";\n" + ";\n".join(
    (*INDEXES, DATASET_VIEW, AR_REVIEW_VIEW, MATCHED_REVIEW_VIEW)
) + ";\n"


def _object_type(conn, name):
    row = conn.execute("SELECT type FROM sqlite_master WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None


def _needs_migration(conn):
    columns = {row[1] for row in conn.execute("PRAGMA table_info(reviews)")}
    return bool(columns and "collector" not in columns) or _object_type(conn, "ar_reviews") == "table"


def _backup(conn, purpose="unified_reviews"):
    directory = DB_PATH.parent / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = directory / f"{DB_PATH.stem}_before_{purpose}_{timestamp}.db"
    backup = sqlite3.connect(path)
    try:
        conn.backup(backup)
    finally:
        backup.close()
    print(f"database backup: {path}", flush=True)
    return path


def _needs_review_link_backfill(conn):
    fields = {row[1] for row in conn.execute("PRAGMA table_info(reviews)")}
    if not {"source", "complex_id", "place_id"} <= fields or _object_type(conn, "ar_properties") != "table":
        return False
    return conn.execute("""
        SELECT 1 FROM reviews r
        JOIN ar_properties a ON a.complex_id=r.complex_id
        JOIN properties p ON p.place_id=a.place_id
        WHERE r.source='apartmentratings' AND r.place_id IS NULL LIMIT 1
    """).fetchone() is not None


def sync_confirmed_review_links(conn):
    """Materialize approved Google foreign keys without changing source IDs."""
    conflict = conn.execute("""
        SELECT r.complex_id FROM reviews r
        JOIN ar_properties a ON a.complex_id=r.complex_id
        JOIN properties p ON p.place_id=a.place_id
        WHERE r.source='apartmentratings' AND r.place_id IS NOT NULL
              AND r.place_id<>a.place_id LIMIT 1
    """).fetchone()
    if conflict:
        raise RuntimeError(f"Conflicting confirmed Google ID for AR complex {conflict[0]}")
    return conn.execute("""
        UPDATE reviews SET place_id=(
            SELECT a.place_id FROM ar_properties a JOIN properties p ON p.place_id=a.place_id
            WHERE a.complex_id=reviews.complex_id
        )
        WHERE source='apartmentratings' AND place_id IS NULL AND EXISTS (
            SELECT 1 FROM ar_properties a JOIN properties p ON p.place_id=a.place_id
            WHERE a.complex_id=reviews.complex_id
        )
    """).rowcount


def refresh_review_views(conn):
    for name in ("property_topic_summary", "reviews_2022_matched", "review_dataset", "ar_reviews"):
        conn.execute(f"DROP VIEW IF EXISTS {name}")
    for statement in (DATASET_VIEW, AR_REVIEW_VIEW, MATCHED_REVIEW_VIEW, TOPIC_SUMMARY_VIEW):
        conn.execute(statement)


def _migrate_reviews(conn):
    columns = {row[1] for row in conn.execute("PRAGMA table_info(reviews)")}
    if columns and "collector" not in columns:
        expected = {"review_id", "place_id", "rating", "text", "posted_at",
                    "owner_reply", "likes", "language", "source"}
        if columns != expected:
            raise RuntimeError("Unrecognized legacy reviews schema; migration was not applied.")
        sources = {row[0] for row in conn.execute("SELECT DISTINCT source FROM reviews")}
        if not sources <= {None, "apify", "outscraper", "google_maps"}:
            raise RuntimeError("Unrecognized legacy review sources; migration was not applied.")
        conn.execute("ALTER TABLE reviews RENAME TO reviews_legacy_google")
        conn.execute(REVIEW_TABLE)
        conn.execute("""
            INSERT INTO reviews (review_id, source, collector, place_id, rating,
                                 text, posted_at, owner_reply, likes, language)
            SELECT review_id, 'google_maps',
                   CASE WHEN source = 'google_maps' THEN NULL ELSE source END,
                   place_id, rating, text, posted_at, owner_reply, likes, language
            FROM reviews_legacy_google
        """)
        conn.execute("DROP TABLE reviews_legacy_google")
    else:
        conn.execute(REVIEW_TABLE)
    if _object_type(conn, "ar_reviews") == "table":
        conn.execute("""
            INSERT INTO reviews
                (review_id, source, collector, complex_id, place_id, rating,
                 aspect_ratings, title, text, owner_reply, reviewer_type,
                 begin_year, end_year, incentivized, posted_at, updated_at, source_url)
            SELECT r.review_id, 'apartmentratings', 'playwright', r.complex_id,
                   p.place_id, r.rating, r.aspect_ratings, r.title, r.text,
                   r.owner_reply, r.reviewer_type, r.begin_year, r.end_year,
                   r.incentivized, r.posted_at, r.updated_at, p.url
            FROM ar_reviews r LEFT JOIN ar_properties p USING(complex_id)
            WHERE 1
            ON CONFLICT(source, review_id) DO NOTHING
        """)
        conn.execute("DROP TABLE ar_reviews")


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    try:
        if _needs_migration(conn):
            _backup(conn)
        elif _needs_review_link_backfill(conn):
            _backup(conn, "review_google_ids")
        conn.executescript("BEGIN IMMEDIATE;\n" + BASE_SCHEMA)
        _migrate_reviews(conn)
        sync_confirmed_review_links(conn)
        for statement in INDEXES:
            conn.execute(statement)
        refresh_review_views(conn)
        conn.commit()
        return conn
    except BaseException:
        conn.rollback()
        conn.close()
        raise
