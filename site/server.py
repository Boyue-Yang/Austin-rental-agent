"""Backend of the Rental Insight website: serves the built frontend and a small JSON API over Boyue's agent.

    python site/server.py                 # http://127.0.0.1:8770  (run from the Austin_housing folder)
    python site/server.py --host 0.0.0.0 --port 7860   # e.g. on Hugging Face Spaces

Standard library only (plus what the agent already needs). Endpoints:
    GET  /api/health                      {"agent": true/false}  (false = no OPENAI_API_KEY)
    GET  /api/property/P123               facts, rating trend, complaint/praise topics with quotes, nearby places
    GET  /api/evidence?id=P123&topic=noise&polarity=neg&k=6   resident reviews behind one topic share
    GET  /api/reviews?id=P123&topic=noise&polarity=neg&offset=0&limit=20   all of them, paged (counts match the shares)
    POST /api/compare {"ids": [...]}      compare_properties (table, key differences, complaint quotes)
    POST /api/ask {"question": "..."}     one agent turn; streams NDJSON lines:
                                          {"type":"tool_start","tool":..,"arguments":..} ... then
                                          {"type":"answer","answer":..,"property_ids":[..],"steps":[..]}
The conversation is kept per browser (X-Session header or cookie), at most 50 conversations in memory.

Deployed split (frontend on Vercel, this API elsewhere): set ALLOWED_ORIGINS to the site's origin(s), comma separated,
so the browser may call the API cross-origin. ASK_LIMIT_HOUR (per visitor) and ASK_LIMIT_DAY (whole server) cap
paid agent calls on a public demo.
"""
import argparse
import json
import logging
import os
import secrets
import sys
import threading
from collections import OrderedDict
from functools import partial
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from src import config  # noqa: E402  (loads .env)
from src.agent import tools  # noqa: E402

DIST = HERE / "web" / "dist"
SESSIONS: "OrderedDict[str, object]" = OrderedDict()
SESSION_LOCK = threading.Lock()
MAX_SESSIONS = 50
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
ASK_LIMIT_HOUR = int(os.getenv("ASK_LIMIT_HOUR", "20"))
ASK_LIMIT_DAY = int(os.getenv("ASK_LIMIT_DAY", "500"))
ASK_LOG: dict = {}  # visitor -> [timestamps]
ASK_DAY = {"day": "", "n": 0}
NEARBY = ["cafe", "restaurant", "chinese_restaurant", "grocery", "entertainment"]


TOPIC_CODES = {"maintenance_repairs", "unit_facilities", "elevators_access", "pests_mold", "noise", "cleanliness",
               "safety_security", "parking", "staff_management", "leasing_process", "fees_deposit", "amenities",
               "unit_building", "location"}


def topic_reviews(pid: str, topic: str, polarity: str, offset: int = 0, limit: int = 20) -> dict:
    """Every lived-experience review labeled `polarity` on `topic` for one property, the same set the topic shares
    in property_summary count (property_topic_summary: lived_experience, REVIEW_MODEL_VERSION, all sources and dates).
    Complaints lowest stars first, praise highest first, then newest. Text is returned exactly as written."""
    import sqlite3
    if topic not in TOPIC_CODES or polarity not in ("neg", "pos"):
        return {"error": "unknown topic or polarity"}
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT place_id FROM property_summary WHERE property_id = ?", (pid,)).fetchone()
        if not row:
            return {"error": "unknown property"}
        m = config.REVIEW_MODEL_VERSION
        where = ("FROM reviews r JOIN review_topics t ON t.source = r.source AND t.review_id = r.review_id "
                 "AND t.model_version = ? JOIN review_labels l ON l.source = r.source AND l.review_id = r.review_id "
                 "AND l.model_version = ? WHERE (r.place_id = ? OR (r.place_id IS NULL AND r.complex_id IN "
                 "(SELECT complex_id FROM ar_properties WHERE place_id = ?))) AND t.topic = ? AND t.label = ? "
                 "AND l.review_type = 'lived_experience'")
        args = (m, m, row[0], row[0], topic, polarity)
        total = conn.execute("SELECT COUNT(*) " + where, args).fetchone()[0]
        order = "r.rating ASC" if polarity == "neg" else "r.rating DESC"
        rows = conn.execute(f"SELECT r.rating, r.posted_at, r.text, r.source {where} "
                            f"ORDER BY {order}, r.posted_at DESC LIMIT ? OFFSET ?", args + (limit, offset)).fetchall()
        return {"total": total, "offset": offset, "reviews": [
            {"stars": int(a) if a is not None else None, "date": (b or "")[:7], "quote": c, "source": d}
            for a, b, c, d in rows]}
    finally:
        conn.close()


def nearby_places(pid: str, per_cat: int = 6) -> dict:
    """Closest open places per category, with coordinates so the map can show them (read straight from nearby_pois)."""
    import sqlite3
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT place_id FROM property_summary WHERE property_id = ?", (pid,)).fetchone()
        if not row:
            return {}
        out = {}
        for cat in NEARBY:
            rows = conn.execute(
                "SELECT name, lat, lng, distance_m, rating, user_rating_count, maps_uri FROM nearby_pois "
                "WHERE place_id = ? AND category = ? AND distance_m <= 2000 "
                "AND (business_status IS NULL OR business_status = 'OPERATIONAL') ORDER BY distance_m",
                (row["place_id"], cat)).fetchall()
            out[cat] = {"total": len(rows), "places": [
                {"name": r["name"], "lat": r["lat"], "lng": r["lng"], "distance_m": round(r["distance_m"] or 0),
                 "rating": r["rating"], "user_rating_count": r["user_rating_count"], "maps_uri": r["maps_uri"]}
                for r in rows[:per_cat]]}
        return out
    finally:
        conn.close()


def property_detail(pid: str) -> dict:
    facts = tools.get_property(pid)
    if "error" in facts:
        return facts
    research = tools.research_property(pid)
    nearby = nearby_places(pid)
    return {"id": facts["id"], "facts": facts, "trend": research.get("rating_trend", []),
            "complaints": research.get("main_complaints", []), "praise": research.get("main_praise", []),
            "nearby": nearby}


def trim(result, limit=6000):
    """Tool results for the browser: enough to draw cards, not the whole payload."""
    text = json.dumps(result, ensure_ascii=False, default=str)
    return result if len(text) <= limit else {"truncated": True, "preview": text[:limit]}


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):  # quieter: API calls only
        if self.path.startswith("/api/"):
            super().log_message(fmt, *args)

    def cors(self):
        origin = self.headers.get("Origin", "")
        if origin and (origin in ALLOWED_ORIGINS or "*" in ALLOWED_ORIGINS):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Session")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def end_headers(self):
        if self.path.startswith("/api/"):
            self.cors()
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def visitor(self):
        return self.headers.get("X-Session") or self.headers.get("X-Forwarded-For", "").split(",")[0].strip() or self.client_address[0]

    def over_limit(self):
        import time
        now = time.time()
        today = time.strftime("%Y-%m-%d")
        with SESSION_LOCK:
            if ASK_DAY["day"] != today:
                ASK_DAY.update(day=today, n=0)
            if ASK_DAY["n"] >= ASK_LIMIT_DAY:
                return "The demo has answered its daily number of questions. Please come back tomorrow."
            log = [t for t in ASK_LOG.get(self.visitor(), []) if now - t < 3600]
            if len(log) >= ASK_LIMIT_HOUR:
                return "You have asked a lot in the last hour. Please wait a bit and try again."
            ASK_LOG[self.visitor()] = log + [now]
            ASK_DAY["n"] += 1
            if len(ASK_LOG) > 5000:
                ASK_LOG.clear()
        return None

    def send_json(self, code, data, cookie=None):
        body = json.dumps(data, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", f"ri_session={cookie}; Path=/api; HttpOnly; SameSite=Lax")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self, max_bytes=8192):
        size = int(self.headers.get("Content-Length", "0") or 0)
        if not 1 <= size <= max_bytes:
            raise ValueError("bad body size")
        return json.loads(self.rfile.read(size))

    # ------------------------------------------------------------------ GET
    def do_GET(self):
        url = urlparse(self.path)
        try:
            if url.path == "/api/health":
                return self.send_json(200, {"agent": bool(os.getenv("OPENAI_API_KEY")), "model": config.AGENT_MODEL})
            if url.path.startswith("/api/property/"):
                pid = url.path.rsplit("/", 1)[-1]
                data = property_detail(pid)
                return self.send_json(404 if "error" in data else 200, data)
            if url.path == "/api/reviews":
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                off = max(0, int(q.get("offset", 0) or 0))
                lim = max(1, min(int(q.get("limit", 20) or 20), 50))
                data = topic_reviews(q.get("id", ""), q.get("topic", ""), q.get("polarity", "neg"), off, lim)
                return self.send_json(400 if "error" in data else 200, data)
            if url.path == "/api/evidence":
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                k = max(1, min(int(q.get("k", 6)), 10))
                # the newest k labeled reviews; the page orders them by stars (complaints low first, praise high first)
                data = tools.get_review_evidence(q.get("id", ""), q.get("topic", ""), q.get("polarity", "neg"), k=k)
                return self.send_json(400 if "error" in data else 200, data)
        except Exception:
            logging.exception("GET %s failed", self.path)
            return self.send_json(500, {"error": "server error, see the server log"})
        if url.path.startswith("/api/"):
            return self.send_json(404, {"error": "unknown endpoint"})
        if not (DIST / url.path.lstrip("/")).exists() or url.path == "/":
            self.path = "/index.html"  # single-page app
        return super().do_GET()

    # ------------------------------------------------------------------ POST
    def do_POST(self):
        url = urlparse(self.path)
        try:
            body = self.read_json()
        except (ValueError, UnicodeError):
            return self.send_json(400, {"error": "send a small JSON body"})
        if url.path == "/api/compare":
            ids = body.get("ids") if isinstance(body, dict) else None
            if not isinstance(ids, list) or not 2 <= len(ids) <= 5:
                return self.send_json(400, {"error": "ids: 2 to 5 property IDs"})
            try:
                return self.send_json(200, tools.compare_properties([str(i) for i in ids]))
            except Exception:
                logging.exception("compare failed")
                return self.send_json(500, {"error": "server error, see the server log"})
        if url.path == "/api/ask":
            return self.ask(body)
        return self.send_json(404, {"error": "unknown endpoint"})

    def ask(self, body):
        question = body.get("question", "") if isinstance(body, dict) else ""
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 800:
            return self.send_json(400, {"error": "question: 1 to 800 characters"})
        if not os.getenv("OPENAI_API_KEY"):
            return self.send_json(503, {"error": "the agent is not configured on this server (no OPENAI_API_KEY)"})
        limited = self.over_limit()
        if limited:
            return self.send_json(429, {"error": limited})
        from src.agent.chat import Agent
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get("ri_session")
        wanted = (self.headers.get("X-Session") or (cookie.value if cookie else "") or "")[:64]
        with SESSION_LOCK:
            sid = wanted if wanted else secrets.token_urlsafe(18)
            if sid not in SESSIONS:
                SESSIONS[sid] = {"agent": Agent(), "lock": threading.Lock()}
                while len(SESSIONS) > MAX_SESSIONS:
                    SESSIONS.popitem(last=False)
            SESSIONS.move_to_end(sid)
            sess = SESSIONS[sid]
        if body.get("reset"):
            sess["agent"].reset()

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Set-Cookie", f"ri_session={sid}; Path=/api; HttpOnly; SameSite=Lax")
        self.end_headers()

        def emit(event):
            try:
                self.wfile.write((json.dumps(event, ensure_ascii=False, default=str) + "\n").encode())
                self.wfile.flush()
            except OSError:
                pass

        with sess["lock"]:  # one turn at a time per conversation
            agent = sess["agent"]
            before = list(agent.history)
            try:
                turn = agent.ask_turn(question.strip(), on_event=emit)
            except Exception as e:
                agent.history = before
                logging.exception("agent turn failed")
                emit({"type": "error", "error": f"The agent failed: {type(e).__name__}. See the server log."})
                return
        steps = [{"tool": c["tool"], "arguments": c["arguments"], "result": trim(c["result"])}
                 for c in turn["tool_calls"]]
        emit({"type": "answer", "answer": turn["answer"], "property_ids": turn["property_ids"], "steps": steps,
              "seconds": turn["seconds"], "cost_usd": round(turn["cost_usd"], 5)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.getenv("PORT", 8770)))
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not DIST.exists():
        print(f"Frontend not built: {DIST} is missing (the API still works).", flush=True)
    server = ThreadingHTTPServer((a.host, a.port), partial(Handler, directory=str(DIST)))
    print(f"Rental Insight: http://{'127.0.0.1' if a.host == '0.0.0.0' else a.host}:{a.port}  "
          f"(agent {'on' if os.getenv('OPENAI_API_KEY') else 'OFF: no OPENAI_API_KEY'})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
