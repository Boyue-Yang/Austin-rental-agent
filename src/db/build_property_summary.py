"""Build property_summary: one row per property, the agent's entry point for search and comparison.

    python -m src.db.build_property_summary

A derived table (dropped and rebuilt on every run), not a view: it parses JSON (amenities, AR ratings), pivots
prices by bedroom count and topic rates by topic, and computes distances in Python. The source data is frozen, so
it is built once; rerun after any change to prices, matches or review labels. Field definitions and coverage:
docs/property_summary.md.

Conventions:
    - NULL means "no data". For amenity flags, 1 = listed on apartments.com, 0 = the property has an amenity list
      that does not mention it (probably absent, not confirmed), NULL = no amenity list.
    - pets_allowed is 1 (pet fees or pet amenities listed) or NULL; never 0, because absence is not a policy.
    - Prices are one snapshot (price_snapshot_date). Student properties (is_student) are usually priced per bed.
    - Topic rates: share of the property's lived-experience reviews labeled neg / pos (review_classifier_v2);
      read them together with n_lived_reviews.
"""
import json
import math
import re
import sqlite3
from datetime import datetime, timezone

import pandas as pd

from src import config

TOPICS = ["maintenance_repairs", "unit_facilities", "elevators_access", "pests_mold", "noise", "cleanliness",
          "safety_security", "parking", "staff_management", "leasing_process", "fees_deposit", "amenities",
          "unit_building", "location"]
BEDS = {"studio": lambda b: b == 0, "1b": lambda b: b == 1, "2b": lambda b: b == 2, "3b": lambda b: b == 3,
        "4b_plus": lambda b: b >= 4}
AR_STATS = {"overallRating": "ar_rating", "reviewCount": "ar_review_count", "maintenance": "ar_maintenance",
            "noise": "ar_noise", "safety": "ar_safety", "officeStaff": "ar_office_staff", "grounds": "ar_grounds",
            "neighborhood": "ar_neighborhood", "recommendedBy": "ar_recommend_share"}


def miles(lat1, lng1, lat2, lng2) -> float:
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def amenity_flags(raw: str | None) -> dict:
    keys = ["has_in_unit_wd", "has_gym", "has_pool", "furnished", "individual_leases", "roommate_matching",
            "shuttle_to_campus"]
    if not isinstance(raw, str) or not raw:  # NULL arrives as NaN from pandas
        return dict.fromkeys(keys + ["pet_amenities"])
    items = {x.strip().lower() for v in json.loads(raw).values() for x in v}
    has = lambda pred: int(any(pred(i) for i in items))
    return {
        "has_in_unit_wd": has(lambda i: i == "washer/dryer" or ("washer" in i and "in unit" in i)),
        "has_gym": has(lambda i: "fitness" in i or i in ("gym", "gymnasium")),
        "has_pool": has(lambda i: i == "pool" or "swimming pool" in i),
        "furnished": has(lambda i: i.startswith("furnished")),
        "individual_leases": has(lambda i: "individual lease" in i),
        "roommate_matching": has(lambda i: "roommate matching" in i),
        "shuttle_to_campus": has(lambda i: "shuttle to campus" in i),
        "pet_amenities": has(lambda i: i in ("dog park", "pet play area", "pet washing station", "pet care")),
    }


def fee_summary(fees: pd.DataFrame) -> dict:
    """Fees of one listing (latest snapshot)."""
    req_mo = fees[(fees.category == "required") & (fees.period == "mo")]
    fixed = req_mo[req_mo.amount_min >= 1]  # submetered utilities show as "$0.01 - $392": usage, not a fixed fee
    variable = req_mo[(req_mo.amount_min.isna()) | (req_mo.amount_min < 1)]
    park = fees[(fees.category == "parking") & (fees.period == "mo") & (fees.amount_min > 0)]
    pet_mo = fees[(fees.category == "pet") & (fees.period == "mo") & (fees.amount_min > 0)]
    pet_once = fees[(fees.category == "pet") & (fees.period == "once") & (fees.amount_min > 0)]
    if len(pet_once) and pet_once.fee_group.notna().any():  # several animal groups: use the first (usually Dogs)
        pet_once = pet_once[pet_once.fee_group == pet_once.fee_group.dropna().iloc[0]]
    return {
        "fees_listed": 1,
        "required_monthly_fixed": round(float(fixed.amount_min.sum()), 2) if len(req_mo) else None,
        "has_variable_utilities": int(len(variable) > 0) if len(req_mo) else None,
        "parking_fee_monthly_min": float(park.amount_min.min()) if len(park) else None,
        "pet_rent_monthly_min": float(pet_mo.amount_min.min()) if len(pet_mo) else None,
        "pet_one_time_total": float(pet_once.amount_min.sum()) if len(pet_once) else None,
        "pet_fees_listed": int(bool(len(fees[fees.category == "pet"]))),
    }


def price_columns(plans: pd.DataFrame) -> dict:
    out = {}
    plans = plans.assign(**{c: pd.to_numeric(plans[c], errors="coerce") for c in ("beds", "rent_min", "rent_max")})
    plans = plans[plans.rent_min > 0]  # AR stores missing rents as ""
    for name, pred in BEDS.items():
        sub = plans[plans.beds.map(lambda b: b is not None and not pd.isna(b) and pred(b))]
        out[f"rent_min_{name}"] = float(sub.rent_min.min()) if len(sub) else None
        out[f"rent_max_{name}"] = float(sub.rent_max.fillna(sub.rent_min).max()) if len(sub) else None
    out["rent_min_any"] = float(plans.rent_min.min()) if len(plans) else None
    return out


def build(conn: sqlite3.Connection) -> pd.DataFrame:
    rd = lambda sql, *p: pd.read_sql_query(sql, conn, params=p)
    props = rd("SELECT place_id, name, address, postal_code, lat, lng, status, website, phone, rating AS google_rating,"
               " review_count AS google_review_count FROM properties")
    links = rd("SELECT l.place_id, a.* FROM ac_links l JOIN ac_properties a ON a.listing_id = l.listing_id")
    links = links.drop_duplicates("place_id")
    ac_plans = rd("SELECT * FROM ac_floor_plans WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM ac_floor_plans f"
                  " WHERE f.listing_id = ac_floor_plans.listing_id)")
    ac_fees = rd("SELECT * FROM ac_fees WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM ac_fees f"
                 " WHERE f.listing_id = ac_fees.listing_id)")
    ar = rd("SELECT place_id, complex_id, management, avg_ratings FROM ar_properties WHERE place_id IS NOT NULL")
    ar_plans = rd("SELECT p.place_id, f.bedrooms AS beds, f.rent_min, f.rent_max, f.fetched_at FROM ar_floor_plans f"
                  " JOIN ar_properties p ON p.complex_id = f.complex_id WHERE p.place_id IS NOT NULL")
    google = rd("SELECT place_id, COUNT(*) AS google_text_reviews, MAX(substr(posted_at, 1, 10)) AS last_review_date"
                " FROM reviews WHERE source = 'google_maps' AND text IS NOT NULL GROUP BY place_id")
    topics = rd("SELECT place_id, topic, n_lived_reviews, share_neg, share_pos FROM property_topic_summary"
                " WHERE model_version = ?", config.REVIEW_MODEL_VERSION)

    link_by = links.set_index("place_id")
    ac_plans_by = dict(tuple(ac_plans.groupby("listing_id")))
    ac_fees_by = dict(tuple(ac_fees.groupby("listing_id")))
    ar_by = ar.drop_duplicates("place_id").set_index("place_id")
    ar_plans_by = dict(tuple(ar_plans.groupby("place_id")))
    senior_re = re.compile(config.SENIOR_NAME_PATTERN, re.I)

    rows = []
    for p in props.itertuples():
        row = p._asdict()
        row.pop("Index")
        row["is_operational"] = int(p.status == "OPERATIONAL")
        row["ut_tower_dist_mi"] = round(miles(p.lat, p.lng, *config.UT_TOWER), 2) if p.lat else None

        a = link_by.loc[p.place_id] if p.place_id in link_by.index else None
        row["ac_listing_id"] = a.listing_id if a is not None else None
        row["ac_url"] = a.url if a is not None else None
        for col in ("year_built", "stories", "total_units", "lease_terms", "walk_score", "transit_score",
                    "bike_score", "sound_score"):
            row[col] = a[col] if a is not None else None
        row["is_student"] = int(a.is_student) if a is not None and pd.notna(a.is_student) else None
        row["is_income_restricted"] = int(a.is_income_restricted) if a is not None and pd.notna(
            a.is_income_restricted) else None
        row["is_senior"] = int(bool(senior_re.search(p.name)) or (a is not None and a.is_senior == 1))

        # prices: apartments.com snapshot, else ApartmentRatings floor plans
        plans = ac_plans_by.get(row["ac_listing_id"])
        if plans is not None and (plans.rent_min > 0).any():
            row.update(price_columns(plans))
            row["price_source"], row["price_snapshot_date"] = "apartments_com", plans.snapshot_date.max()
            units = plans.available_units.dropna()
            row["available_units"] = int(units.sum()) if len(units) else None
            row["earliest_available"] = plans.available_date.dropna().min() if plans.available_date.notna().any() \
                else None
        else:
            arp = ar_plans_by.get(p.place_id)
            if arp is not None and (pd.to_numeric(arp.rent_min, errors="coerce") > 0).any():
                row.update(price_columns(arp))
                row["price_source"], row["price_snapshot_date"] = "apartmentratings", str(arp.fetched_at.max())[:10]
            else:
                row.update(price_columns(pd.DataFrame(columns=["beds", "rent_min", "rent_max"])))
                row["price_source"] = row["price_snapshot_date"] = None
            row["available_units"] = row["earliest_available"] = None
        row["rent_per_bed"] = row["is_student"] if row["rent_min_any"] is not None else None

        fees = ac_fees_by.get(row["ac_listing_id"])
        row.update(fee_summary(fees) if fees is not None else
                   dict.fromkeys(["fees_listed", "required_monthly_fixed", "has_variable_utilities",
                                  "parking_fee_monthly_min", "pet_rent_monthly_min", "pet_one_time_total",
                                  "pet_fees_listed"]))
        flags = amenity_flags(a.amenities if a is not None else None)
        pets = [flags.pop("pet_amenities"), row.pop("pet_fees_listed")]
        row.update(flags)
        row["pets_allowed"] = 1 if 1 in pets else None

        r = ar_by.loc[p.place_id] if p.place_id in ar_by.index else None
        stats = json.loads(r.avg_ratings).get("stats", {}) if r is not None and r.avg_ratings else {}
        for k, col in AR_STATS.items():
            v = stats.get(k)
            row[col] = v if v not in (None, 0) else None  # AR uses 0 for "no data"
        mgmt = a.management_company if a is not None and pd.notna(a.management_company) else None
        if not mgmt and r is not None and r.management:
            mgmt = re.sub(r"\*+$", "", r.management).strip()
        row["management_company"] = mgmt
        rows.append(row)

    df = pd.DataFrame(rows).merge(google, on="place_id", how="left")
    commute = rd("SELECT place_id, destination, mode, minutes FROM commute_times")
    if len(commute):
        tower = commute[commute.destination == "tower"].pivot(index="place_id", columns="mode", values="minutes")
        tower.columns = [f"{m}_min_tower" for m in tower.columns]
        nearest = commute.groupby(["place_id", "mode"]).minutes.min().unstack()
        nearest.columns = [f"{m}_min_nearest_campus" for m in nearest.columns]
        df = df.merge(tower, on="place_id", how="left").merge(nearest, on="place_id", how="left")
    df["google_text_reviews"] = df.google_text_reviews.fillna(0).astype(int)
    if len(topics):
        n = topics.groupby("place_id").n_lived_reviews.max().rename("n_lived_reviews")
        neg = topics.pivot(index="place_id", columns="topic", values="share_neg").add_suffix("_neg_rate")
        pos = topics.pivot(index="place_id", columns="topic", values="share_pos").add_suffix("_pos_rate")
        df = df.merge(n, on="place_id", how="left").merge(neg, on="place_id", how="left").merge(
            pos, on="place_id", how="left")
    df["n_lived_reviews"] = df.get("n_lived_reviews", pd.Series(dtype=float)).fillna(0).astype(int)
    df["topic_model_version"] = config.REVIEW_MODEL_VERSION
    df["built_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # short stable ID for the agent and the UI (a small LLM miscopies 27-character place_ids); properties are frozen
    df = df.sort_values("place_id").reset_index(drop=True)
    df["property_id"] = [f"P{i + 1:03d}" for i in range(len(df))]
    order = (["property_id", "place_id", "name", "address", "postal_code", "lat", "lng", "status", "is_operational", "website", "phone",
              "ac_listing_id", "ac_url", "ut_tower_dist_mi",
              "walk_min_tower", "bike_min_tower", "transit_min_tower",
              "walk_min_nearest_campus", "bike_min_nearest_campus", "transit_min_nearest_campus",
              "google_rating", "google_review_count", "google_text_reviews", "last_review_date",
              "price_source", "price_snapshot_date", "rent_per_bed", "rent_min_any"]
             + [f"rent_{m}_{b}" for b in BEDS for m in ("min", "max")]
             + ["available_units", "earliest_available",
                "fees_listed", "required_monthly_fixed", "has_variable_utilities", "parking_fee_monthly_min",
                "pet_rent_monthly_min", "pet_one_time_total", "pets_allowed",
                "has_in_unit_wd", "has_gym", "has_pool", "furnished", "individual_leases", "roommate_matching",
                "shuttle_to_campus",
                "year_built", "stories", "total_units", "management_company", "lease_terms",
                "walk_score", "transit_score", "bike_score", "sound_score",
                "is_student", "is_senior", "is_income_restricted"]
             + list(AR_STATS.values())
             + ["n_lived_reviews"] + [f"{t}_neg_rate" for t in TOPICS] + [f"{t}_pos_rate" for t in TOPICS]
             + ["topic_model_version", "built_at"])
    return df.reindex(columns=order)


def main() -> None:
    from src.db.schema import connect
    conn = connect()
    df = build(conn)
    with conn:
        conn.execute("DROP TABLE IF EXISTS property_summary")
        df.to_sql("property_summary", conn, index=False)
        conn.execute("CREATE UNIQUE INDEX idx_property_summary_place ON property_summary(place_id)")
        conn.execute("CREATE UNIQUE INDEX idx_property_summary_id ON property_summary(property_id)")
    conn.close()
    cov = df.notna().mean().round(3)
    print(f"property_summary: {len(df)} rows x {df.shape[1]} columns")
    print("coverage (non-NULL share) of columns below 100%:")
    print(cov[cov < 1].to_string())


if __name__ == "__main__":
    main()
