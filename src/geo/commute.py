"""Walking and cycling time from every property to the campus destinations, on the OpenStreetMap street network.

    python -m src.geo.commute            # download the networks once (cached), compute, write commute_times

Method: osmnx downloads the walk and bike networks for the area around all properties (cached as GraphML in
data/raw/osm/). Each property and each campus point is snapped to its nearest network node; the shortest path by
length is found with Dijkstra (one run per destination on the reversed graph, so one-way streets are respected for
bikes). distance = path length + the two snapping distances; minutes = distance / speed (config.WALK_SPEED_KMH,
BIKE_SPEED_KMH). Not included: waiting at traffic lights, hills. Rows with mode walk/bike and source osm are
replaced; transit rows (Google) are kept.
"""
import time
from datetime import datetime, timezone

import networkx as nx
import pandas as pd

from src import config

MODES = {"walk": config.WALK_SPEED_KMH, "bike": config.BIKE_SPEED_KMH}
BUFFER_DEG = 0.02  # about 2 km around the outermost properties


def graph(mode: str, bbox: tuple[float, float, float, float]):
    import osmnx as ox
    path = config.OSM_DIR / f"austin_{mode}.graphml"
    if path.exists():
        return ox.load_graphml(path)
    config.OSM_DIR.mkdir(parents=True, exist_ok=True)
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(config.OSM_DIR / "cache")
    t0 = time.time()
    g = ox.graph_from_bbox(bbox, network_type=mode, simplify=True, retain_all=False)
    ox.save_graphml(g, path)
    print(f"  downloaded {mode} network: {len(g):,} nodes, {g.number_of_edges():,} edges in {time.time() - t0:.0f}s",
          flush=True)
    return g


def compute(props: pd.DataFrame) -> pd.DataFrame:
    import osmnx as ox
    bbox = (props.lng.min() - BUFFER_DEG, props.lat.min() - BUFFER_DEG,
            props.lng.max() + BUFFER_DEG, props.lat.max() + BUFFER_DEG)  # (west, south, east, north)
    dests = pd.DataFrame([(k, lat, lng) for k, (_, lat, lng) in config.CAMPUS_POINTS.items()],
                         columns=["destination", "lat", "lng"])
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for mode, kmh in MODES.items():
        # keep the largest strongly connected part: otherwise a property snapped to a one-way dead end (bike) has
        # no route at all
        g = ox.truncate.largest_component(graph(mode, bbox), strongly=True)
        o_nodes, o_snap = ox.distance.nearest_nodes(g, props.lng.values, props.lat.values, return_dist=True)
        d_nodes, d_snap = ox.distance.nearest_nodes(g, dests.lng.values, dests.lat.values, return_dist=True)
        rev = g.reverse(copy=False)
        speed = kmh * 1000 / 60  # metres per minute
        for d, d_node, d_off in zip(dests.destination, d_nodes, d_snap):
            dist = nx.single_source_dijkstra_path_length(rev, d_node, weight="length")  # node -> destination
            for pid, o_node, o_off in zip(props.place_id, o_nodes, o_snap):
                metres = dist.get(o_node)
                metres = None if metres is None else metres + o_off + d_off
                rows.append((pid, d, mode, None if metres is None else round(metres, 1),
                             None if metres is None else round(metres / speed, 1), "osm", None, now))
        print(f"  {mode}: {len(props)} properties x {len(dests)} destinations; median snap "
              f"{pd.Series(o_snap).median():.0f} m, max {pd.Series(o_snap).max():.0f} m", flush=True)
    return pd.DataFrame(rows, columns=["place_id", "destination", "mode", "distance_m", "minutes", "source",
                                       "detail", "computed_at"])


def main() -> None:
    from src.db.schema import connect
    conn = connect()
    props = pd.read_sql_query("SELECT place_id, name, lat, lng FROM properties WHERE lat IS NOT NULL", conn)
    out = compute(props)
    with conn:
        conn.execute("DELETE FROM commute_times WHERE source = 'osm'")
        conn.executemany("INSERT INTO commute_times VALUES (?,?,?,?,?,?,?,?)", out.itertuples(index=False))
    conn.close()
    tower = out[out.destination == "tower"].pivot(index="place_id", columns="mode", values="minutes")
    print(f"stored {len(out):,} rows; unreachable: {out.minutes.isna().sum()}")
    print("minutes to the Tower:\n" + tower.describe().round(1).to_string())


if __name__ == "__main__":
    main()
