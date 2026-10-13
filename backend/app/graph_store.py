"""Cache করা GraphML থেকে graph load আর nearest node খোঁজা।"""
import weakref
from pathlib import Path

import networkx as nx
import numpy as np
import osmnx as ox

from app.config import GRAPH_PATH, HOTSPOT_FLAGS
from app.geo import haversine_m


def _to_bool(value) -> bool:
    # GraphML এ bool string হিসেবে save হয়
    return str(value).strip().lower() == "true"


EDGE_DTYPES = {
    "length_m": float,
    "v_free_kmh": float,
    **{flag: _to_bool for flag in HOTSPOT_FLAGS.values()},
}
GRAPH_DTYPES = {"v_max_kmh": float}


def load_graph(path: Path = GRAPH_PATH) -> nx.MultiDiGraph:
    if not path.exists():
        raise FileNotFoundError(f"{path} নেই। আগে scripts/prepare_graph.py চালাও।")
    return ox.load_graphml(path, edge_dtypes=EDGE_DTYPES, graph_dtypes=GRAPH_DTYPES)


def nearest_node(g: nx.MultiDiGraph, lat: float, lng: float) -> int:
    return int(ox.distance.nearest_nodes(g, X=lng, Y=lat))


def edge_midpoints(g: nx.MultiDiGraph) -> tuple[list[tuple[int, int, int]], np.ndarray, np.ndarray]:
    """প্রতিটা edge এর key আর রাস্তার geometry বরাবর মাঝখানের lat/lng।"""
    keys, lats, lngs = [], [], []
    for u, v, k, data in g.edges(keys=True, data=True):
        geom = data.get("geometry")
        if geom is not None:
            mid = geom.interpolate(0.5, normalized=True)
            lng, lat = mid.x, mid.y
        else:
            lng = (g.nodes[u]["x"] + g.nodes[v]["x"]) / 2
            lat = (g.nodes[u]["y"] + g.nodes[v]["y"]) / 2
        keys.append((u, v, k))
        lats.append(lat)
        lngs.append(lng)
    return keys, np.array(lats), np.array(lngs)


# Graph শেষ হলে cache থেকেও যায় (id() আবার ব্যবহার হলে ভুল graph এর midpoint ফেরত দিত)
_midpoint_cache: "weakref.WeakKeyDictionary[nx.MultiDiGraph, tuple]" = weakref.WeakKeyDictionary()


def nearest_edge(g: nx.MultiDiGraph, lat: float, lng: float) -> tuple[int, int, int]:
    """Click এর সবচেয়ে কাছের রাস্তা, মাঝখানের বিন্দু ধরে। Midpoint গুলো প্রথমবার একবার হিসাব হয়।"""
    if g not in _midpoint_cache:
        _midpoint_cache[g] = edge_midpoints(g)
    keys, lats, lngs = _midpoint_cache[g]
    return keys[int(np.argmin(haversine_m(lats, lngs, lat, lng)))]


def edge_coords(g: nx.MultiDiGraph, u: int, v: int, k: int) -> list[tuple[float, float]]:
    """Edge এর আকার (lat, lng) বিন্দু হিসেবে, map এ আঁকার জন্য।"""
    geom = g.edges[u, v, k].get("geometry")
    if geom is not None:
        return [(round(y, 6), round(x, 6)) for x, y in geom.coords]
    return [(round(g.nodes[n]["y"], 6), round(g.nodes[n]["x"], 6)) for n in (u, v)]
