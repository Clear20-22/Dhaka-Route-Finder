import networkx as nx
import pytest

from app.config import GRAPH_PATH, HOTSPOT_FLAGS, load_weights
from app.cost import CostContext, build_search_graph
from app.scenario import Scenario
from app.search.base import SearchGraph


@pytest.fixture(scope="session")
def w() -> dict:
    return load_weights()


@pytest.fixture(scope="session")
def real_graph():
    if not GRAPH_PATH.exists():
        pytest.skip("dhaka_drive.graphml নেই; scripts/prepare_graph.py চালাও")
    from app.graph_store import load_graph
    return load_graph()


def edge_data(length_m=1000.0, v_free_kmh=30.0, road_class="main", **flags) -> dict:
    """হাতে বানানো edge, prepare_graph.py যেমন attribute বসায়।"""
    d = {"length_m": length_m, "v_free_kmh": v_free_kmh, "road_class": road_class}
    d.update({f: False for f in HOTSPOT_FLAGS.values()})
    d.update(flags)
    return d


def tiny_osm_graph(edges: dict[tuple[int, int], dict], coords: dict[int, tuple[float, float]],
                   v_max_kmh: float = 60.0) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph(v_max_kmh=v_max_kmh)
    for n, (lat, lng) in coords.items():
        g.add_node(n, y=lat, x=lng)
    for (u, v), data in edges.items():
        g.add_edge(u, v, **data)
    return g


def make_sg(g: nx.MultiDiGraph, w: dict, **scenario) -> tuple[SearchGraph, CostContext]:
    s = Scenario(**{"time": "12:00", "day": "TUE", "month": 1, **scenario})
    ctx = CostContext.build(g, s, w)
    return build_search_graph(g, ctx), ctx
