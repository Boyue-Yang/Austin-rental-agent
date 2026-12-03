"""Rule checks on the agent's answers: is what it says backed by the tool results? (report only, no model calls)

    issues = check_answer(answer, evidence=[...tool result texts...], user_texts=[...], tool_calls_this_turn=3)

Each issue is {"type", "severity" (high / medium / low), "detail"}. Checks:
  ungrounded_number   a number in the answer is not in any tool result, the user's messages or the system prompt
                      (rounding, 0.22 <-> 22% and sums / differences of two dollar amounts are accepted)
  general_knowledge   the same, in a turn that called no tool: facts from the model's own knowledge
  quote_not_found     a quoted sentence is not in the reviews the tools returned (quote_paraphrased: partly)
  ungrounded_property a property of the database is named in the answer but no tool result or user message has it
  senior_not_flagged  a senior community or closed property is named without saying so
  not_english / internal_name / internal_id / price_caveat   format rules of the system prompt
Evidence is everything the model could see: tool results of this and earlier turns, plus the user's messages.
Precision over recall: when unsure, a check stays silent, so every issue is worth a look.
"""
import bisect
import re
from functools import lru_cache

from src.agent.prompt import SYSTEM_PROMPT
from src.agent.tools import GENERIC_WORDS, TOOLS, WORD, _db, _norm

NUM = re.compile(r"(?<![\w.])(\$\s?)?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(\s?%)?(?![\w])")
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
URL = re.compile(r"https?://\S+|www\.\S+")
QUOTE = re.compile(r"[“\"](?=\S)([^”\"\n]{25,}?)(?<=\S)[”\"]")  # no space just inside the marks: '"*" means' is no quote
LIST_MARKER = re.compile(r"(?m)^\s*\d+[.)]\s")
CJK = re.compile(r"[一-鿿]")
SNAKE = re.compile(r"(?<![\w/.\-])[a-z]+(?:_[a-z0-9]+)+(?![\w/])")
SHORT_ID = re.compile(r"(?<![A-Za-z0-9])P\d{3}(?![0-9])")
PRICE_CAVEAT = re.compile(r"snapshot|2026-11-27|nov(ember)?\.? 27|change|confirm|as of|current", re.I)
SENIOR_WORDS = re.compile(r"senior|55\+|60\+|62\+|age-restricted|older adults", re.I)
CLOSED_WORDS = re.compile(r"closed|not operational|no longer", re.I)
SMALL_INT = 12  # bare integers up to this are counts like "3 options", "2 beds", "12 months": not checked
MIN_QUOTE_WORDS = 6
SEVERITY = {"ungrounded_number": "high", "general_knowledge": "high", "quote_not_found": "high",
            "ungrounded_property": "high", "senior_not_flagged": "high", "quote_paraphrased": "medium",
            "not_english": "medium", "internal_name": "medium", "internal_id": "low", "price_caveat": "low"}


def _issue(kind: str, detail: str) -> dict:
    return {"type": kind, "severity": SEVERITY[kind], "detail": detail}


def _words(text: str) -> list[str]:
    return WORD.findall(text.lower())


# ------------------------------------------------------------------------------------------------------- numbers
DISTANCE_UNIT = re.compile(r"\s*(miles?(?![a-z])|mi(?![a-z])|km(?![a-z])|kilomet)", re.I)
METERS_PER = {"mi": 1609.344, "km": 1000.0}  # tools give distances in meters; answers may convert them


def _numbers(text: str) -> list[tuple[float, int, bool, str, str | None]]:
    """(value, decimals, is_money, as written, distance unit 'mi' / 'km' / None) for each number in text."""
    out = []
    for m in NUM.finditer(text):
        whole, frac = m.group(2).replace(",", ""), m.group(3) or ""
        unit = DISTANCE_UNIT.match(text, m.end())
        unit = None if not unit else ("km" if unit.group(1).lower().startswith("k") else "mi")
        out.append((float(whole + frac), max(len(frac) - 1, 0), bool(m.group(1)), m.group(0).strip(), unit))
    return out


class _NumberIndex:
    """Numbers of the evidence, searchable with a tolerance; dollar amounts also as pairwise sums and differences."""

    def __init__(self, texts: list[str]):
        values, money = set(), set()
        for text in texts:
            for v, _, is_money, _, _ in _numbers(text):
                values.add(v)
                if 0 < v < 1:
                    values.add(round(v * 100, 6))  # 0.22 -> 22 (%)
                if is_money:
                    money.add(v)
        money = sorted(money)
        combos = {a + b for i, a in enumerate(money) for b in money[i:]} | \
                 {abs(a - b) for i, a in enumerate(money) for b in money[i + 1:]}
        self.values, self.combos = sorted(values), sorted(combos)

    @staticmethod
    def _near(arr: list[float], v: float, tol: float) -> bool:
        i = bisect.bisect_left(arr, v - tol)
        return i < len(arr) and arr[i] <= v + tol

    def has(self, v: float, decimals: int, is_money: bool, unit: str | None = None) -> bool:
        tol = 0.5 * 10 ** -decimals + 1e-9  # rounding to the precision written: 4.25 -> "4.3", 22.4 -> "22"
        if unit:  # "0.6 miles" from distance_m 965 or distance_km 0.97
            for factor in (METERS_PER[unit], METERS_PER[unit] / 1000):
                if self._near(self.values, v * factor, tol * factor):
                    return True
        return self._near(self.values, v, tol) or (is_money and self._near(self.combos, v, tol))


def _check_numbers(answer: str, index: _NumberIndex, evidence_text: str) -> list[str]:
    text = QUOTE.sub(" ", URL.sub(" ", answer))  # numbers inside quotes are checked with the quote
    bad = [d for d in DATE.findall(text) if d not in evidence_text]
    text = LIST_MARKER.sub(" ", DATE.sub(" ", text)).replace("24/7", " ")
    for v, decimals, is_money, written, unit in _numbers(text):
        if not is_money and "%" not in written and decimals == 0 and v <= SMALL_INT and not unit:
            continue
        if not index.has(v, decimals, is_money, unit):
            bad.append(written)
    return list(dict.fromkeys(bad))


# -------------------------------------------------------------------------------------------------------- quotes
def _check_quotes(answer: str, evidence_grams: set) -> list[dict]:
    issues = []
    for q in QUOTE.findall(answer):
        fragments = [f for f in re.split(r"\.\.\.|…|\[\.\.\.\]", q) if len(_words(f)) >= 4]
        grams = [g for f in fragments for g in zip(*(_words(f)[i:] for i in range(4)))]
        if len(_words(q)) < MIN_QUOTE_WORDS or not grams:
            continue
        found = sum(g in evidence_grams for g in grams) / len(grams)
        short = q if len(q) <= 90 else q[:87] + "..."
        if found < 0.5:
            issues.append(_issue("quote_not_found", f'"{short}" ({found:.0%} of it is in the reviews)'))
        elif found < 0.9:
            issues.append(_issue("quote_paraphrased", f'"{short}" (only {found:.0%} word for word)'))
    return issues


# ---------------------------------------------------------------------------------------------------- properties
@lru_cache(maxsize=1)
def _property_patterns() -> list[tuple[str, str, str, str, bool, bool]]:
    """(id, name, full normalized, core normalized, is_senior, is_closed) for names that can be spotted in text.
    One-word core names that are ordinary words or areas of the system prompt ("Domain", "Mueller") are left out."""
    conn = _db()
    rows = conn.execute("SELECT property_id, name, is_senior, is_operational FROM property_summary").fetchall()
    conn.close()
    prompt_norm = f" {' '.join(_words(SYSTEM_PROMPT))} "
    out = []
    for r in rows:
        full, core = _norm(r["name"])
        core = " ".join(w for w in core.split() if not w.isdigit()) or core  # "villages ben white 55" -> without 55
        if (" " not in core and len(core) < 4) or f" {core} " in prompt_norm:  # "Domain", "West Campus": areas
            core = full if " " in full and f" {full} " not in prompt_norm else ""
        out.append((r["property_id"], r["name"], full, core, r["is_senior"] == 1, r["is_operational"] == 0))
    return out


def _mentioned(answer: str) -> list[tuple]:
    """Properties named in the answer (full name, or core name written with a capital letter)."""
    words = _words(answer)
    norm = f" {' '.join(words)} "
    core_norm = f" {' '.join(w for w in words if w not in GENERIC_WORDS)} "  # "The Villages at Ben White"
    found = []
    for p in _property_patterns():
        _, name, full, core, *_ = p
        if f" {full} " in norm:
            found.append(p)
        elif core and (f" {core} " in norm or (" " in core and f" {core} " in core_norm)):
            first = core.split()[0]
            if re.search(rf"\b{re.escape(first[0].upper() + first[1:])}", answer) or \
                    re.search(rf"\b{re.escape(first.upper())}\b", answer):
                found.append(p)
    return found


# ---------------------------------------------------------------------------------------------------------- main
def check_answer(answer: str, evidence: list[str], user_texts: list[str] | None = None,
                 tool_calls_this_turn: int = 0, raw_answer: str | None = None) -> list[dict]:
    """Rule checks of one answer against what the model could see; see the module docstring."""
    if not answer:
        return []
    user_texts = user_texts or []
    evidence_text = "\n".join(evidence)
    issues = []

    # numbers
    index = _NumberIndex(evidence + user_texts + [SYSTEM_PROMPT])
    bad = _check_numbers(answer, index, evidence_text + "\n".join(user_texts))
    if bad:
        kind = "general_knowledge" if tool_calls_this_turn == 0 else "ungrounded_number"
        issues.append(_issue(kind, "not in the tool results: " + ", ".join(bad[:10])))

    # quotes
    ev_words = _words(evidence_text)
    issues += _check_quotes(answer, set(zip(*(ev_words[i:] for i in range(4)))))

    # properties: named without evidence; senior / closed ones named without saying so
    ev_norm = f" {' '.join(ev_words)} {' '.join(_words(' '.join(user_texts)))} "
    for pid, name, full, core, senior, closed in _mentioned(answer):
        if pid not in evidence_text and f" {full} " not in ev_norm and not (core and f" {core} " in ev_norm):
            issues.append(_issue("ungrounded_property", f"{name} is named but no tool returned it"))
        if senior and not SENIOR_WORDS.search(answer):
            issues.append(_issue("senior_not_flagged", f"{name} is a senior community"))
        if closed and not CLOSED_WORDS.search(answer):
            issues.append(_issue("senior_not_flagged", f"{name} is closed"))

    # format rules
    cjk = CJK.findall(answer)
    if len(cjk) >= 4:
        issues.append(_issue("not_english", f"the answer contains Chinese text ({len(cjk)} characters)"))
    tool_names = {t["name"] for t in TOOLS}
    internal = [w for w in SNAKE.findall(URL.sub(" ", answer))] + \
               [n for n in tool_names if re.search(rf"\b{n}\b", answer)]
    if internal:
        issues.append(_issue("internal_name", "field or tool names: " + ", ".join(dict.fromkeys(internal))))
    if raw_answer and SHORT_ID.search(raw_answer):
        issues.append(_issue("internal_id", "property IDs were written (removed before display)"))
    if re.search(r"\$\s?\d", QUOTE.sub(" ", answer)) and "apartments.com snapshot" in evidence_text and \
            not PRICE_CAVEAT.search(answer):
        issues.append(_issue("price_caveat", "prices quoted without saying they are a dated snapshot"))
    return issues
