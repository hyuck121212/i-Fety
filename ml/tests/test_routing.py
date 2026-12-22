import json
import random
import sys
from pathlib import Path

import networkx as nx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml"))
from ifety_ml.routing import BALANCED, SHORTEST, Graph, NoRoute, cost  # noqa: E402


def E(i, a, b, n, risk=0.0, crossing=False, walkable=True):
    return {"id": i, "a": a, "b": b, "len": n, "risk": risk, "crossing": crossing, "walkable": walkable}


N = {"a": (0, 0), "b": (100, 0), "c": (50, 50), "z": (500, 500)}


def test_prefers_lower_index_within_detour_limit():
    g = Graph(N, [E("1", "a", "b", 100, .9), E("2", "a", "c", 65, .1), E("3", "c", "b", 65, .1)])
    o = g.options("a", "b")
    assert o[0]["edges"] == ["1"] and o[1]["edges"] == ["2", "3"]


def test_detour_limit_is_respected():
    g = Graph(N, [E("1", "a", "b", 100, .9), E("2", "a", "c", 90, 0), E("3", "c", "b", 90, 0)])
    assert len(g.options("a", "b")) == 1


def test_unknown_is_not_treated_as_low_risk():
    assert cost(E("1", "a", "b", 100, None), BALANCED) > cost(E("1", "a", "b", 100, 0.0), BALANCED)
    g = Graph(N, [E("1", "a", "b", 100, None)])
    assert g.options("a", "b")[0]["unknown_ratio"] == 1 and g.options("a", "b")[0]["mean_risk"] is None


def test_no_route_blocked_and_unwalkable():
    g = Graph(N, [E("1", "a", "b", 100), E("2", "b", "c", 80, walkable=False)])
    for args in [("a", "z"), ("a", "c")]:
        with pytest.raises(NoRoute):
            g.options(*args)
    with pytest.raises(NoRoute):
        g.options("a", "b", frozenset({"1"}))
    with pytest.raises(KeyError):
        g.options("a", "nowhere")


def test_bad_graph_inputs_are_rejected():
    for bad in (E("1", "a", "q", 1), ):
        with pytest.raises(ValueError):
            Graph(N, [bad])
    with pytest.raises(ValueError):
        Graph(N, [E("1", "a", "b", 1), E("1", "a", "c", 1)])
    for bad in (E("1", "a", "b", -5), E("1", "a", "b", 5, 1.5), E("1", "a", "b", float("nan"))):
        with pytest.raises(ValueError):
            Graph(N, [bad]).options("a", "b")


def test_parallel_edges_use_cheaper_one():
    g = Graph(N, [E("1", "a", "b", 120), E("2", "a", "b", 100)])
    assert g.options("a", "b")[0]["edges"] == ["2"]


def test_dijkstra_and_astar_match_networkx_on_town():
    t = json.loads((ROOT / "web/src/data/town.json").read_text("utf-8"))
    g = Graph({k: tuple(v) for k, v in t["nodes"].items()}, t["edges"])
    r = random.Random(1)
    for w in (SHORTEST, BALANCED):
        m = nx.Graph()
        for e in t["edges"]:
            if e["walkable"]:
                m.add_edge(e["a"], e["b"], w=cost(e, w))
        for _ in range(60):
            a, b = r.sample(sorted(m), 2)
            if not nx.has_path(m, a, b):
                continue
            ref = nx.shortest_path_length(m, a, b, "w")
            for astar in (False, True):
                assert abs(sum(cost(g.edges[i], w) for i in g.search(a, b, w, astar=astar)[1]) - ref) < 1e-6
