"""Shared helpers for loading and cleaning review text for analysis."""
import html
import re

import pandas as pd

from src.db.schema import connect

# Apartment-locator agencies were picked up by the property search; their reviews are not about a property.
NON_PROPERTY = re.compile(r"locator|locating|apartment hunters", re.I)


def clean_text(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def load_google_reviews(zips: list[str] | None = None) -> pd.DataFrame:
    """English Google Maps reviews with text, excluding locator agencies."""
    sql = """SELECT review_id, canonical_place_id AS place_id, property_name, postal_code,
                    rating, posted_at, text
             FROM review_dataset
             WHERE source = 'google_maps' AND language LIKE 'en%' AND text IS NOT NULL"""
    params: list[str] = []
    if zips:
        sql += f" AND postal_code IN ({','.join('?' * len(zips))})"
        params = list(zips)
    conn = connect()
    df = pd.read_sql_query(sql + " ORDER BY review_id", conn, params=params)
    conn.close()
    df = df[~df["property_name"].fillna("").str.contains(NON_PROPERTY)].copy()
    df["text"] = df["text"].map(clean_text)
    df = df[df["text"].str.len() > 0]
    df["rating"] = df["rating"].astype(int)
    return df.reset_index(drop=True)


GENERIC_NAME_WORDS = {
    "the", "at", "on", "of", "by", "a", "an", "apartments", "apartment", "apts", "apt", "homes", "home",
    "student", "living", "austin", "tx", "atx", "luxury", "housing", "residences", "community", "leasing",
    "office", "center", "and", "&",
}


def name_variants(name: str) -> list[str]:
    """A property's full name and its distinctive core, longest first
    ("The Castilian" -> "Castilian", "Villas on Rio Apartments" -> "Villas on Rio")."""
    name = re.split(r"\s+[-|–(]\s*|\s*\(", name or "")[0].strip()
    words = name.split()
    while words and words[0].lower() in GENERIC_NAME_WORDS:
        words.pop(0)
    while words and words[-1].lower() in GENERIC_NAME_WORDS:
        words.pop()
    return [v for v in sorted({name, " ".join(words)}, key=len, reverse=True) if len(v) >= 4]


def rating_group(r: int) -> str:
    return "1" if r == 1 else "5" if r == 5 else "2-4"
