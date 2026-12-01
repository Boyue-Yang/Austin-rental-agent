"""Draft Google Maps -> ApartmentRatings links with inspectable evidence.

Run: python -m src.analysis.match_properties

The database is opened read-only. No proposed link is treated as reviewed.
Generated files are drafts; keep human decisions separately before rerunning.
Only the standard library is required.
"""
import argparse
import csv
import difflib
import hashlib
import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, unquote

from src import config

VERSION = "address-name-geo-v3-collected-reviews"
NAME_STOP = {
    "the", "apartments", "apartment", "homes", "home", "austin", "at", "in",
    "tx", "texas", "living", "community",
    "condominiums", "condominium", "condos", "condo",
}
STREET_WORDS = {
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw",
    "street": "st", "avenue": "ave", "boulevard": "blvd", "drive": "dr",
    "road": "rd", "lane": "ln", "place": "pl", "court": "ct", "circle": "cir",
    "parkway": "pkwy", "highway": "hwy", "trail": "trl", "terrace": "ter",
    "expressway": "expy", "cove": "cv", "saint": "st",
}
ROAD_SUFFIXES = {
    "st", "ave", "blvd", "dr", "rd", "ln", "pl", "ct", "cir", "pkwy", "trl",
    "ter", "expy", "cv", "loop", "way",
}
BUSINESS_NAME = re.compile(
    r"locator|locating|leasing center|leasing office|property management|management company",
    re.I,
)
FIELDS = (
    "place_id", "google_name", "google_address", "google_postal_code",
    "in_ar_zip_coverage", "status", "candidate_complex_id", "ar_name", "ar_address",
    "ar_postal_code", "ar_text_review_count", "name_similarity", "name_containment",
    "address_match", "website_match", "alias_supported", "evidence_urls", "evidence_note",
    "distance_m", "ranking_score",
    "score_gap", "flags", "data_warnings", "review_reason", "candidate_count",
    "google_website", "ar_website", "ar_url",
)
FLAG_LABELS = {
    "name_difference": "名称有差异，需核对别名或历史名称",
    "postal_mismatch": "两边邮编不一致",
    "house_number_conflict": "门牌号不一致",
    "street_disagreement": "街道写法或街道名称不一致",
    "street_type_conflict": "街道类型不一致，例如 Drive 与 Place",
    "coordinate_disagreement": "坐标距离超过 250 米",
    "possible_business_or_leasing_office": "可能是中介、管理公司或租赁办公室",
    "missing_house_number": "至少一边地址缺少明确门牌号",
    "shared_google_address": "Google 中同一地址有多个档案",
    "shared_ar_address": "AR 中同一地址有多个档案",
    "multiple_strong_candidates": "同一 Google 公寓存在多个较强 AR 候选",
    "close_runner_up": "第一与第二候选的分数接近",
    "insufficient_combined_evidence": "现有证据尚未满足较强候选规则",
    "competing_google_records": "多个 Google 档案都有独立的较强证据指向同一 AR 档案",
    "weaker_candidate_than_other_google_record": "另一个 Google 档案与此 AR 档案的对应证据更强",
}


def words(value: str) -> list[str]:
    value = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", value.lower())


def normalize_name(value: str) -> str:
    return " ".join(word for word in words(value) if word not in NAME_STOP)


def normalize_address(value: str) -> str:
    value = (value or "").lower()
    value = re.sub(r"\baustin\s*,\s*(?:tx|texas)\b.*$", "", value)
    # Google sometimes prepends a business name or appointment instructions.
    segments = value.split(",")
    street = next((part.strip() for part in segments
                   if re.match(r"^\s*\d+[a-z]?\s+\S", part)), None)
    value = street if street is not None else segments[0]
    # Some AR rows omit the comma before "Austin, Tx".
    value = re.sub(r"\baustin\s*,\s*(?:tx|texas)\b.*$", "", value).split(",")[0]
    value = re.split(r"\s+(?:suite|ste|unit|apt|bldg|building)\b|\s*#", value)[0]
    value = re.sub(r"\bmartin\s+luther\s+king(?:\s+jr\.?)?\b", "mlk", value)
    value = re.sub(r"\b(?:interstate(?:\s+(?:hwy|highway))?|i\s*h|i)[ -]*35\b", "i35", value)
    tokens = [re.sub(r"(?<=\d)(?:st|nd|rd|th)$", "", token) for token in words(value)]
    return " ".join(STREET_WORDS.get(token, token) for token in tokens)


def similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return max(
        difflib.SequenceMatcher(None, left.replace(" ", ""), right.replace(" ", "")).ratio(),
        difflib.SequenceMatcher(None, " ".join(sorted(left.split())), " ".join(sorted(right.split()))).ratio(),
    )


def website_key(value: str) -> str:
    if not value:
        return ""
    value = value.strip()
    # Outscraper sometimes encodes the query separator into the URL path.
    for _ in range(2):
        if "%3f" in value.lower() or "%253f" in value.lower():
            value = unquote(value)
    parts = urlsplit(value if "://" in value else "https://" + value)
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = re.sub(r"/+", "/", unquote(parts.path)).rstrip("/").lower()
    path = re.sub(r"/ils/\d+(?:/.*)?$", "", path)
    path = re.sub(r"/(?:index|default)\.(?:aspx?|html?|php)$", "", path)
    if host in {"google.com", "maps.google.com", "maps.app.goo.gl", "apartmentratings.com",
                "apartments.com", "facebook.com", "instagram.com", "linktr.ee"}:
        return ""
    if not path and host in {"greystar.com", "camdenliving.com", "americancampus.com",
                             "rentcafe.com", "amli.com", "cortland.com"}:
        return ""
    return host + path if host else ""


def name_contains(left: str, right: str) -> bool:
    first, second = set(left.split()), set(right.split())
    if not first or not second or not (first <= second or second <= first):
        return False
    shared = {token for token in first & second if not token.isdigit()}
    return len(shared) >= 2 or any(len(token) >= 6 for token in shared)


def distance_m(left: dict, right: dict) -> float | None:
    if any(row.get(key) is None for row in (left, right) for key in ("lat", "lng")):
        return None
    lat1, lon1, lat2, lon2 = map(
        math.radians, (left["lat"], left["lng"], right["lat"], right["lng"])
    )
    value = math.sin((lat2 - lat1) / 2) ** 2
    value += math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * math.asin(min(1.0, math.sqrt(value)))


def prepare(rows: list[dict], id_field: str) -> list[dict]:
    prepared, seen = [], set()
    for raw in rows:
        row = dict(raw)
        identifier = row.get(id_field)
        if not isinstance(identifier, str) or not identifier or identifier in seen:
            raise ValueError(f"{id_field} must be a unique, nonempty string: {identifier!r}")
        seen.add(identifier)
        row["name_key"] = normalize_name(row.get("name"))
        info = row.get("info") or {}
        if isinstance(info, str):
            info = json.loads(info)
        row["official_website"] = row.get("website") or info.get("url") or ""
        row["website_key"] = website_key(row["official_website"])
        row["address_key"] = normalize_address(row.get("address"))
        number = re.match(r"^(\d+[a-z]?)\b", row["address_key"])
        row["house_number"] = number.group(1) if number else None
        row["street_key"] = row["address_key"][number.end():].strip() if number else ""
        tokens = row["street_key"].split()
        row["road_suffix"] = tokens[-1] if tokens and tokens[-1] in ROAD_SUFFIXES else None
        row["street_core"] = " ".join(tokens[:-1]) if row["road_suffix"] else row["street_key"]
        for key, lower, upper in (("lat", -90, 90), ("lng", -180, 180)):
            value = row.get(key)
            if value in (None, ""):
                row[key] = None
            else:
                row[key] = float(value)
                if not math.isfinite(row[key]) or not lower <= row[key] <= upper:
                    raise ValueError(f"Invalid {key} for {identifier}: {value!r}")
        prepared.append(row)
    return prepared


def address_agrees(google: dict, ar: dict) -> bool:
    if not google["house_number"] or google["house_number"] != ar["house_number"]:
        return False
    if google["address_key"] == ar["address_key"]:
        return True
    # Missing "Street" is common; explicitly different street types are a conflict.
    return bool(
        google["street_core"] and google["street_core"] == ar["street_core"]
        and (not google["road_suffix"] or not ar["road_suffix"])
    )


def evaluate_pair(google: dict, ar: dict, distance: float | None) -> dict:
    name_score = similarity(google["name_key"], ar["name_key"])
    same_name = bool(google["name_key"] and google["name_key"] == ar["name_key"])
    same_house = bool(google["house_number"] and google["house_number"] == ar["house_number"])
    same_address = address_agrees(google, ar)
    contained_name = name_contains(google["name_key"], ar["name_key"])
    same_website = bool(google["website_key"] and google["website_key"] == ar["website_key"]
                        and google.get("unique_website") and ar.get("unique_website"))
    street_score = similarity(google["street_core"], ar["street_core"])
    flags = []
    if google.get("postal_code") and ar.get("postal_code") and google["postal_code"] != ar["postal_code"]:
        flags.append("postal_mismatch")
    if google["house_number"] and ar["house_number"] and not same_house:
        flags.append("house_number_conflict")
    if same_house and not same_address and street_score < 0.55:
        flags.append("street_disagreement")
    if (same_house and google["street_core"] == ar["street_core"]
            and google["road_suffix"] and ar["road_suffix"]
            and google["road_suffix"] != ar["road_suffix"]):
        flags.append("street_type_conflict")
    if distance is not None and distance > 250:
        flags.append("coordinate_disagreement")
    if BUSINESS_NAME.search(google.get("name") or "") or BUSINESS_NAME.search(ar.get("name") or ""):
        flags.append("possible_business_or_leasing_office")
    if not google["house_number"] or not ar["house_number"]:
        flags.append("missing_house_number")

    address_score = 1.0 if same_address else (0.4 if same_house else 0.0)
    geo_score = max(0.0, 1.0 - distance / 400) if distance is not None else 0.0
    # This score ranks candidates. It is not a calibrated probability.
    score = 0.45 * name_score + 0.35 * address_score + 0.20 * geo_score
    strong_rule = (
        same_address and (name_score >= 0.75 or contained_name) and distance is not None and distance <= 250
        or same_name and same_house and distance is not None and distance <= 80
        or same_website and same_address and distance is not None and distance <= 1000
        or same_website and same_name and distance is not None and distance <= 250
    )
    if same_website and strong_rule:
        score = max(score, 0.94 + 0.05 * geo_score)
    plausible = bool(
        same_address
        or same_website and distance is not None and distance <= 1000
        or same_name and distance is not None and distance <= 1500
        or name_score >= 0.7 and distance is not None and distance <= 500
    )
    return {
        "complex_id": ar["complex_id"], "ar_name": ar["name"],
        "ar_address": ar["address"], "ar_postal_code": ar.get("postal_code"),
        "ar_text_review_count": ar.get("text_review_count"),
        "ar_website": ar["official_website"],
        "ar_url": ar.get("url"), "name_similarity": round(name_score, 4),
        "name_containment": contained_name, "website_match": same_website,
        "address_match": same_address, "name_match": same_name,
        "distance_m": round(distance, 1) if distance is not None else None,
        "ranking_score": round(score, 4), "strong_rule": bool(strong_rule),
        "plausible": plausible, "flags": flags, "_score": score,
    }


def credible_identity_evidence(summary: dict) -> bool:
    """A weak nearby guess must not block a clearly supported Google record."""
    if summary["address_match"]:
        return True
    conflicting = {
        "house_number_conflict", "missing_house_number", "street_disagreement",
        "street_type_conflict",
    }
    return bool(
        summary["name_similarity"] is not None and summary["name_similarity"] >= 0.9
        and summary["distance_m"] is not None and summary["distance_m"] <= 80
        and not conflicting.intersection(summary["flags"])
    )


def build_drafts(google_rows: list[dict], ar_rows: list[dict], coverage: set[str], evidence=None):
    evidence = evidence or {}
    google_rows = prepare(google_rows, "place_id")
    ar_rows = prepare(ar_rows, "complex_id")
    google_addresses = Counter(row["address_key"] for row in google_rows if row["house_number"])
    ar_addresses = Counter(row["address_key"] for row in ar_rows if row["house_number"])
    for rows in (google_rows, ar_rows):
        websites = Counter(row["website_key"] for row in rows if row["website_key"])
        for row in rows:
            row["unique_website"] = bool(row["website_key"] and websites[row["website_key"]] == 1)
    summaries, details = [], []
    for google in google_rows:
        candidates = []
        for ar in ar_rows:
            distance = distance_m(google, ar)
            exact_name = bool(google["name_key"] and google["name_key"] == ar["name_key"])
            exact_address = address_agrees(google, ar)
            exact_website = bool(google["website_key"] and google["website_key"] == ar["website_key"])
            nearby = distance is not None and distance <= 500
            same_zip = bool(google.get("postal_code") and google["postal_code"] == ar.get("postal_code"))
            if not (exact_name or exact_address or exact_website or nearby or same_zip):
                continue
            if not (exact_name or exact_address or exact_website or nearby):
                if similarity(google["name_key"], ar["name_key"]) < 0.7:
                    continue
            pair = evaluate_pair(google, ar, distance)
            source = evidence.get((google["place_id"], ar["complex_id"]))
            pair.update(alias_supported=bool(source), evidence_urls=source["source_urls"] if source else [],
                        evidence_note=source.get("note", "") if source else "")
            if source and pair["address_match"] and distance is not None and distance <= 250:
                pair["strong_rule"] = True
                pair["_score"] = max(pair["_score"], 0.94 + 0.05 * max(0, 1-distance/400))
                pair["ranking_score"] = round(pair["_score"], 4)
            if google["house_number"] and google_addresses[google["address_key"]] > 1:
                pair["flags"].append("shared_google_address")
            if ar["house_number"] and ar_addresses[ar["address_key"]] > 1:
                pair["flags"].append("shared_ar_address")
            candidates.append(pair)
        # A nearby weak guess must not hide a lower-scoring exact-address rename.
        candidates.sort(key=lambda row: (not row["plausible"], -row["_score"], row["complex_id"]))
        plausible_candidates = [row for row in candidates if row["plausible"]]
        top = plausible_candidates[0] if plausible_candidates else None
        gap = top["_score"] - plausible_candidates[1]["_score"] if len(plausible_candidates) > 1 else None
        status = "no_reliable_candidate"
        flags = list(top["flags"]) if top else []
        if top and top["plausible"]:
            status = "needs_review"
            if top["name_similarity"] < 0.75 and not top["name_containment"] and not (
                    top["website_match"] and top["address_match"]) and not top["alias_supported"]:
                flags.append("name_difference")
            if not top["strong_rule"] and not flags:
                flags.append("insufficient_combined_evidence")
            if any(row["strong_rule"] for row in candidates[1:]):
                flags.append("multiple_strong_candidates")
            if gap is not None and gap < 0.08:
                flags.append("close_runner_up")
            warnings = []
            if top["website_match"] and top["strong_rule"]:
                corroborated = {"postal_mismatch", "coordinate_disagreement", "shared_ar_address"}
                if top["name_match"] and top["distance_m"] is not None and top["distance_m"] <= 250:
                    corroborated.update({"house_number_conflict", "street_disagreement", "street_type_conflict"})
                warnings = [flag for flag in flags if flag in corroborated]
                flags = [flag for flag in flags if flag not in corroborated]
            if top["strong_rule"] and not flags:
                status = "strong_candidate"
        else:
            warnings = []
        matched = top if top and top["plausible"] else {}
        summaries.append({
            "place_id": google["place_id"], "google_name": google["name"],
            "google_address": google["address"], "google_postal_code": google.get("postal_code"),
            "in_ar_zip_coverage": google.get("postal_code") in coverage,
            "status": status, "candidate_complex_id": matched.get("complex_id"),
            "ar_name": matched.get("ar_name"), "ar_address": matched.get("ar_address"),
            "ar_postal_code": matched.get("ar_postal_code"),
            "ar_text_review_count": matched.get("ar_text_review_count"),
            "ar_website": matched.get("ar_website"),
            "name_similarity": matched.get("name_similarity"),
            "name_containment": matched.get("name_containment"),
            "website_match": matched.get("website_match"),
            "alias_supported": matched.get("alias_supported"),
            "evidence_urls": matched.get("evidence_urls", []),
            "evidence_note": matched.get("evidence_note", ""),
            "address_match": matched.get("address_match"), "distance_m": matched.get("distance_m"),
            "ranking_score": matched.get("ranking_score"),
            "score_gap": round(gap, 4) if gap is not None and matched else None,
            "flags": sorted(set(flags)) if matched else [], "candidate_count": len(plausible_candidates),
            "data_warnings": sorted(set(warnings)),
            "google_website": google.get("website"), "ar_url": matched.get("ar_url"),
        })
        # Keep every plausible alternative and at least the top three for inspection.
        for rank, pair in enumerate(candidates, 1):
            if rank <= 3 or pair["plausible"]:
                details.append({
                    "place_id": google["place_id"], "google_name": google["name"],
                    "google_address": google["address"], "rank": rank,
                    **{key: value for key, value in pair.items() if key != "_score"},
                })
    reverse = defaultdict(list)
    for summary in summaries:
        if summary["candidate_complex_id"]:
            reverse[summary["candidate_complex_id"]].append(summary)
    for group in reverse.values():
        credible = [row for row in group if credible_identity_evidence(row)]
        if len(credible) > 1:
            for summary in group:
                summary["status"] = "needs_review"
                summary["flags"] = sorted(set(summary["flags"]) | {"competing_google_records"})
        elif len(credible) == 1 and len(group) > 1:
            for summary in group:
                if summary is not credible[0]:
                    summary["status"] = "needs_review"
                    summary["flags"] = sorted(set(summary["flags"]) | {
                        "weaker_candidate_than_other_google_record",
                    })
    for summary in summaries:
        if summary["status"] == "strong_candidate":
            reasons = ["官网链接一致且分别唯一"] if summary["website_match"] else []
            if summary["alias_supported"]:
                reasons.append("已找到支持名称对应关系的来源，详见证据列")
            if summary["address_match"]:
                reasons.append("标准化街道地址一致")
            if summary["name_containment"]:
                reasons.append("名称一致或包含同一主要名称")
            reasons.append(f"坐标相距 {summary['distance_m']} 米")
            summary["review_reason"] = "；".join(reasons) + "；仍是未核验候选"
        elif summary["status"] == "no_reliable_candidate":
            summary["review_reason"] = "暂无可靠候选，保留 Google 数据"
        else:
            summary["review_reason"] = "；".join(FLAG_LABELS.get(flag, flag) for flag in summary["flags"])
    return summaries, details


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            line = json.dumps(row, ensure_ascii=False)
            for separator in ("\u0085", "\u2028", "\u2029"):
                line = line.replace(separator, f"\\u{ord(separator):04x}")
            stream.write(line + "\n")


def write_table(directory: Path, name: str, rows: list[dict], fields) -> None:
    write_jsonl(directory / f"{name}.jsonl", rows)
    with (directory / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: ";".join(str(value) for value in item) if isinstance(item, list) else item
                             for key, item in row.items()})


def build_ar_inventory(ar_rows, summaries, details):
    """Keep secondary AR profiles visible even when Google has another top choice."""
    reverse = defaultdict(dict)
    for row in summaries:
        if row["candidate_complex_id"]:
            reverse[row["candidate_complex_id"]][row["place_id"]] = {
                **row, "candidate_role": "primary",
            }
    for pair in details:
        if pair["plausible"] and (credible_identity_evidence(pair) or pair["website_match"]):
            reverse[pair["complex_id"]].setdefault(pair["place_id"], {
                **pair, "status": "alternative_candidate", "candidate_role": "alternative",
            })
    inventory = []
    for row in ar_rows:
        proposals = sorted(reverse[row["complex_id"]].values(),
                           key=lambda p: (-p["ranking_score"], p["place_id"]))
        strong = [p for p in proposals if p["status"] == "strong_candidate"]
        status = "strong_candidate" if strong else (
            "needs_review" if proposals else "no_reliable_google_match")
        inventory.append({"complex_id": row["complex_id"], "ar_name": row["name"], "ar_address": row["address"],
                          "ar_postal_code": row["postal_code"], "ar_text_review_count": row["text_review_count"],
                          "status": status, "strong_google_place_id": strong[0]["place_id"] if strong else None,
                          "google_place_ids": [p["place_id"] for p in proposals],
                          "google_names": [p["google_name"] for p in proposals],
                          "google_candidate_roles": [p["candidate_role"] for p in proposals],
                          "ar_url": row.get("url")})
    return inventory


def run(database: Path, directory: Path, minimum_reviews: int = 5, evidence_file: Path | None = None) -> dict:
    if minimum_reviews < 1:
        raise ValueError("minimum_reviews must be positive")
    database = database.resolve()
    conn = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN")
        google = [dict(row) for row in conn.execute("SELECT * FROM properties ORDER BY place_id")]
        ar_total = conn.execute("SELECT COUNT(*) FROM ar_properties").fetchone()[0]
        ar = [dict(row) for row in conn.execute("""
            SELECT a.*, r.text_review_count
            FROM ar_properties a
            JOIN (
                SELECT complex_id, COUNT(*) AS text_review_count
                FROM reviews
                WHERE source='apartmentratings' AND LENGTH(TRIM(COALESCE(text,'')))>0
                GROUP BY complex_id
            ) r ON r.complex_id=a.complex_id
            WHERE r.text_review_count>=?
            ORDER BY a.complex_id
        """, (minimum_reviews,))]
    finally:
        conn.close()
    evidence_file = evidence_file or directory / "identity_evidence.jsonl"
    sources = [json.loads(line) for line in evidence_file.read_text(encoding="utf-8").splitlines() if line.strip()] if evidence_file.exists() else []
    google_ids, ar_ids = {row["place_id"] for row in google}, {row["complex_id"] for row in ar}
    evidence = {}
    for source in sources:
        if (source.get("place_id") not in google_ids or source.get("complex_id") not in ar_ids
                or not source.get("source_urls") or not source.get("note")):
            raise ValueError("Identity evidence must reference current native IDs and include sources and a note")
        key = (source["place_id"], source["complex_id"])
        if key in evidence:
            raise ValueError(f"Duplicate identity evidence: {key}")
        evidence[key] = source
    summaries, details = build_drafts(google, ar, set(config.AR_ZIP_CODES), evidence)
    directory.mkdir(parents=True, exist_ok=True)
    write_table(directory, "property_match_draft", summaries, FIELDS)
    write_jsonl(directory / "property_match_candidates.jsonl", details)
    strong = [row for row in summaries if row["status"] == "strong_candidate"]
    review = [{**row, "review_decision": "", "confirmed_complex_id": "", "review_notes": ""}
              for row in summaries if row["status"] == "needs_review"]
    unmatched = [row for row in summaries if row["status"] == "no_reliable_candidate"]
    write_table(directory, "property_match_strong", strong, FIELDS)
    write_table(directory, "property_match_review", review,
                (*FIELDS, "review_decision", "confirmed_complex_id", "review_notes"))
    review_ids = {row["place_id"] for row in review}
    review_candidates = [row for row in details if row["place_id"] in review_ids]
    detail_fields = tuple(details[0]) if details else ("place_id", "complex_id", "rank")
    write_table(directory, "property_match_review_candidates", review_candidates, detail_fields)
    write_table(directory, "property_match_unmatched", unmatched, FIELDS)
    write_jsonl(directory / "identity_evidence.jsonl", sources)
    inventory = build_ar_inventory(ar, summaries, details)
    inventory_fields = ("complex_id", "ar_name", "ar_address", "ar_postal_code", "ar_text_review_count",
                        "status", "strong_google_place_id", "google_place_ids", "google_names",
                        "google_candidate_roles", "ar_url")
    write_table(directory, "ar_match_inventory", inventory, inventory_fields)
    ar_review = [{**row, "review_decision": "", "confirmed_google_place_id": "", "review_notes": ""}
                 for row in inventory if row["status"] == "needs_review"]
    write_table(directory, "ar_match_review", ar_review,
                (*inventory_fields, "review_decision", "confirmed_google_place_id", "review_notes"))
    ar_review_ids = {row["complex_id"] for row in ar_review}
    write_table(directory, "ar_match_review_candidates",
                [row for row in details if row["complex_id"] in ar_review_ids], detail_fields)
    field_notes = {
        "place_id": "Google原生ID，始终按字符串保存；全表保留全部Google公寓。",
        "candidate_complex_id": "AR候选原生ID，按字符串保存；空值表示暂时没有可靠候选。",
        "ar_text_review_count": f"数据库中该AR公寓的实际去重、有正文评论数；只允许至少{minimum_reviews}条的公寓参与。",
        "status": {"strong_candidate": "多项证据支持的较强候选，尚未人工批准写入正式关联。",
                   "needs_review": "有合理候选，但存在地址、名称、坐标或档案冲突，需复核。",
                   "no_reliable_candidate": "暂无可靠AR候选，保留Google数据。"},
        "name_similarity": "去除通用公寓词后比较名字字符串，取紧凑拼写和词序排序后相似度的较高值；不是语义概率。",
        "name_containment": "两名称包含同一主要名称，仅多出副标题等词；单独的数字不会被当作强名称证据。",
        "address_match": "标准化门牌号与街道一致；处理方向缩写、街道后缀及Google地址中的楼盘名前缀。",
        "website_match": "两边官方链接标准化后一致，且该链接在各自参与匹配的数据中唯一。",
        "alias_supported": "另有可追溯的官网重定向、官网说明、物业回复或AR楼盘介绍支持名称对应关系。",
        "evidence_urls": "名称对应证据的来源链接；具体说明在evidence_note列。",
        "ranking_score": "候选排序分，基础为0.45*名称+0.35*地址+0.20*地理；明确官网或别名证据可加分，不是匹配正确概率。",
        "score_gap": "第一候选减第二候选的排序分；小于0.08会提示候选接近；只有一个候选时为空。",
        "flags": "仍影响身份判断的复核原因；中文解释见review_reason。",
        "data_warnings": "元数据仍有差异，但已被其他独立身份依据解释；保留以便追溯。",
        "distance_m": "两个平台经纬度之间的直线距离，单位米。",
        "review_decision": "待人工填写，例如accept/reject/uncertain；脚本不会自行填写或写入数据库。",
        "confirmed_complex_id": "人工最终选择的AR原生ID；可从review_candidates表查看其他候选。",
        "review_notes": "人工复核备注。",
        "strong_google_place_id": "从AR角度看，较强候选对应的Google原生ID；仍需人工批准后再写入正式关联。",
        "google_candidate_roles": "primary表示该AR是该Google的首选；alternative表示有独立身份线索支持的其他AR档案，避免漏掉旧名档案。",
        "identifier_storage": "JSONL中的原生ID为字符串，是后续程序关联时的权威值。",
    }
    (directory / "property_match_fields.json").write_text(json.dumps(field_notes, ensure_ascii=False, indent=2), encoding="utf-8")
    assert len(summaries) == len(google_ids) and {row["place_id"] for row in summaries} == google_ids
    assert all(row["complex_id"] in ar_ids for row in details)
    assert len({row["candidate_complex_id"] for row in strong}) == len(strong), "Strong links must not share an AR ID"
    payload = json.dumps({"google": google, "ar": ar, "identity_evidence": sources}, sort_keys=True, ensure_ascii=False).encode()
    report = {
        "version": VERSION, "generated_at": datetime.now(timezone.utc).isoformat(),
        "database": str(database), "input_sha256": hashlib.sha256(payload).hexdigest(),
        "google_properties": len(google), "ar_properties": len(ar),
        "minimum_ar_text_reviews": minimum_reviews,
        "ar_catalog_properties": ar_total, "ar_excluded_below_minimum": ar_total-len(ar),
        "google_outside_ar_zip_coverage": sum(not row["in_ar_zip_coverage"] for row in summaries),
        "status_counts": dict(Counter(row["status"] for row in summaries)),
        "status_by_coverage": {
            label: dict(Counter(row["status"] for row in summaries if row["in_ar_zip_coverage"] == covered))
            for label, covered in (("within_configured_zips", True), ("outside_configured_zips", False))
        },
        "flags": dict(Counter(flag for row in summaries for flag in row["flags"])),
        "candidate_pairs_exported": len(details),
        "ar_status_counts": dict(Counter(row["status"] for row in inventory)),
        "ar_reviews_by_match_status": {status: sum(row["ar_text_review_count"] for row in inventory if row["status"] == status)
                                       for status in sorted({row["status"] for row in inventory})},
        "identity_evidence_records": len(sources),
        "data_warnings": dict(Counter(flag for row in summaries for flag in row["data_warnings"])),
        "approved_links_written": 0,
        "notes": [
            "All output links are unreviewed proposals. No database records were changed.",
            "Ranking scores are heuristic, not probabilities or measured match accuracy.",
            "Ranking starts at 0.45*name + 0.35*address + 0.20*geo; unique official-site or checked alias evidence can boost it.",
            "Every Google property remains in the draft, even without an AR candidate.",
            "AR eligibility uses actual stored nonempty-text review counts, not listing counts.",
            "Postal coverage is reported separately and does not exclude cross-ZIP candidates.",
            "Multiple AR records may refer to one property; such cases require review.",
            "The AR inventory also retains identity-supported secondary profiles; a Google top-choice table alone would miss those profiles.",
            "Score gaps compare plausible identity candidates only; weak geographic diagnostics cannot hide a plausible match.",
        ],
    }
    (directory / "property_match_summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=config.DB_PATH)
    parser.add_argument("--output-dir", type=Path, default=config.DB_PATH.parent / "matching")
    parser.add_argument("--min-reviews", type=int, default=5)
    parser.add_argument("--evidence-file", type=Path)
    args = parser.parse_args()
    run(args.database, args.output_dir, args.min_reviews, args.evidence_file)
