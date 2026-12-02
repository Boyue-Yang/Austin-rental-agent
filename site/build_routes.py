"""Precompute walk and bike routes from every property on the website to the 7 campus points.

    python site/build_routes.py            # writes site/web/public/routes/P001.json ... (one small file per place)

Uses the same OSM street graphs as the commute minutes (data/raw/osm/austin_{walk,bike}.graphml) and shortest
distance, so the line on the map matches the minutes shown on the page. Needs networkx (no osmnx). Each mode loads
one big graph (a few minutes, a few GB of memory); routes are then one Dijkstra per campus point.
Output per place: {"gdc": {"walk": [[lng, lat], ...], "bike": [...]}, ...}
"""
import json
import math
import sys
import time
from pathlib import Path

import networkx as nx
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OSM = ROOT / "data" / "raw" / "osm"
PLACES = HERE / "web" / "public" / "data" / "places.json"
OUT = HERE / "web" / "public" / "routes"


def parse_line(wkt):
    inner = wkt[wkt.index("(") + 1: wkt.rindex(")")]
    return [tuple(float(v) for v in pt.split()[:2]) for pt in inner.split(",")]


def load(mode):
    t = time.time()
    g = nx.read_graphml(OSM / f"austin_{mode}.graphml")
    xy = {n: (float(d["x"]), float(d["y"])) for n, d in g.nodes(data=True)}
    # one weighted simple digraph: shortest parallel edge, keep its geometry
    h = nx.DiGraph()
    for u, v, d in g.edges(data=True):
        w = float(d.get("length", 0) or 0)
        if h.has_edge(u, v) and h[u][v]["w"] <= w:
            continue
        h.add_edge(u, v, w=w, geom=d.get("geometry"))
    del g
    print(f"{mode}: {h.number_of_nodes()} nodes, {h.number_of_edges()} edges, {time.time() - t:.0f}s", flush=True)
    return h, xy


def nearest(index, lng, lat):
    ids, X, Y = index
    k = math.cos(math.radians(lat))
    return ids[int(np.argmin(((X - lng) * k) ** 2 + (Y - lat) ** 2))]


def simplify(pts, tol=0.00003):
    """Douglas-Peucker in degrees (~3 m); keeps files small."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy) or 1e-12
        far, fd = None, tol
        for i in range(a + 1, b):
            x0, y0 = pts[i]
            d = abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / L
            if d > fd:
                far, fd = i, d
        if far is not None:
            keep[far] = True
            stack += [(a, far), (far, b)]
    return [p for p, k in zip(pts, keep) if k]


def main():
    data = json.loads(PLACES.read_text(encoding="utf-8"))
    places, campus = data["places"], data["campus"]
    routes = {p["id"]: {} for p in places}
    for mode in ("walk", "bike"):
        h, xy = load(mode)
        ids = list(xy)
        items = (ids, np.array([xy[n][0] for n in ids]), np.array([xy[n][1] for n in ids]))
        src = {p["id"]: nearest(items, p["lng"], p["lat"]) for p in places}
        rev = h.reverse(copy=False)
        for key, c in campus.items():
            t = time.time()
            dn = nearest(items, c["lng"], c["lat"])
            pred, _ = nx.dijkstra_predecessor_and_distance(rev, dn, weight="w")
            got = 0
            for pid, n in src.items():
                if n not in pred:
                    continue
                line = [xy[n]]
                while n != dn:
                    nxt = pred[n][0]  # next hop toward the campus point in the original graph
                    e = h[n][nxt]
                    if e["geom"]:
                        seg = parse_line(e["geom"])
                        if math.dist(seg[0], line[-1]) > math.dist(seg[-1], line[-1]):
                            seg.reverse()
                        line += seg[1:]
                    else:
                        line.append(xy[nxt])
                    n = nxt
                line = [(round(x, 5), round(y, 5)) for x, y in simplify(line)]
                routes[pid].setdefault(key, {})[mode] = line
                got += 1
            print(f"  {mode} -> {key}: {got}/{len(src)} routes, {time.time() - t:.0f}s", flush=True)
        del h, xy, rev
    OUT.mkdir(parents=True, exist_ok=True)
    total = 0
    for pid, r in routes.items():
        f = OUT / f"{pid}.json"
        f.write_text(json.dumps(r, separators=(",", ":")), encoding="utf-8")
        total += f.stat().st_size
    print(f"{len(routes)} files -> {OUT} ({total / 1e6:.1f} MB)")


if __name__ == "__main__":
    sys.exit(main())
