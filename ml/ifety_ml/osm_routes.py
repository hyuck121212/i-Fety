"""실제 OSM 보행망에서 그래프 품질과 탐색 알고리즘을 비교한다(로컬 연구 전용).

위험지표는 해당 구역 고유 관측의 이상 점수이며, 관측 구간에서 40m 이내인 도로에만 붙인다.
공개 결과에는 구역 이름·좌표·경로 없이 전체 평균만 남긴다.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from .risk import F  # noqa: F401  (저장된 모델을 읽을 때 필요)

import joblib
import networkx as nx
import numpy as np
import osmnx as ox
import pandas as pd

from .routing import BALANCED, SHORTEST, Graph, NoRoute

ROOT = Path(__file__).resolve().parents[2]
CROSS = {"crossing"}


def main() -> None:
    ox.settings.useful_tags_way = ["highway", "foot", "access", "footway", "name"]
    G = ox.graph_from_xml(ROOT / "data/private/daegu_walk.osm", bidirectional=True, simplify=False, retain_all=True)
    hw = lambda d: {d["highway"]} if isinstance(d.get("highway"), str) else set(d.get("highway") or [])  # noqa: E731
    total = G.number_of_edges()
    bad = [(u, v, k) for u, v, k, d in G.edges(keys=True, data=True)
           if hw(d) & {"motorway", "motorway_link", "trunk", "trunk_link", "construction", "proposed", "raceway"}
           or d.get("foot") in ("no", "private") or d.get("access") in ("private", "no")]
    G.remove_edges_from(bad)
    G.remove_nodes_from(list(nx.isolates(G)))
    G = ox.simplify_graph(G, edge_attrs_differ=["footway"])
    comp = max(nx.weakly_connected_components(G), key=len)
    P = ox.project_graph(G, to_crs="EPSG:5186")
    with sqlite3.connect(ROOT / "data/private/research.sqlite") as con:
        ps = pd.read_sql("SELECT * FROM passes", con)
    z = joblib.load(ROOT / f"artifacts/private/risk_{json.loads((ROOT / 'data/public/risk_eval.json').read_text('utf-8'))['selected']}.joblib")
    ps["s"] = z["det"].score(ps[z["features"]].to_numpy(float))
    ps["pct"] = ps.s.rank(pct=True)
    seg = ps.groupby(["school", "segment"]).agg(r=("pct", "mean"), a=("lat0", "mean"), b=("lon0", "mean"), c=("lat1", "mean"), d=("lon1", "mean")).reset_index()
    import pyproj
    t = pyproj.Transformer.from_crs(4326, 5186, always_xy=True).transform
    x, y = t(((seg.b + seg.d) / 2).to_numpy(), ((seg.a + seg.c) / 2).to_numpy())
    nodes = {str(n): (d["x"], d["y"]) for n, d in P.nodes(data=True)}
    edges, seen, near = [], set(), []
    for u, v, k, d in P.edges(keys=True, data=True):
        key = (min(u, v), max(u, v), round(d["length"], 1))
        if key in seen:
            continue
        seen.add(key)
        g = d.get("geometry")
        cx, cy = (g.interpolate(.5, normalized=True).coords[0] if g is not None else
                  ((nodes[str(u)][0] + nodes[str(v)][0]) / 2, (nodes[str(u)][1] + nodes[str(v)][1]) / 2))
        dist = np.hypot(x - cx, y - cy)
        i = int(dist.argmin())
        near.append(dist[i])
        L = max(d["length"], float(np.hypot(nodes[str(u)][0] - nodes[str(v)][0], nodes[str(u)][1] - nodes[str(v)][1])))
        edges.append({"id": f"{u}-{v}-{k}", "a": str(u), "b": str(v), "len": L, "walkable": True,
                      "risk": float(seg.r[i]) if dist[i] < 40 else None, "crossing": d.get("footway") in CROSS})
    R = Graph(nodes, edges)
    rng, N = np.random.default_rng(1), list(nodes)
    XY = np.array(list(nodes.values()))
    rows, nor, tm, ex = [], 0, {"dijkstra": [], "astar": []}, {"dijkstra": [], "astar": []}
    for _ in range(300):
        a = int(rng.integers(len(N)))
        c = np.flatnonzero((d := np.hypot(*(XY - XY[a]).T)) < 900)
        c = c[d[c] > 300]
        if not len(c):
            continue
        s, e = N[a], N[int(rng.choice(c))]
        try:
            costs = []
            for name, star in (("dijkstra", False), ("astar", True)):
                t0 = time.perf_counter()
                _, es, n = R.search(s, e, BALANCED, astar=star)
                tm[name].append((time.perf_counter() - t0) * 1000)
                ex[name].append(n)
                costs.append(sum(R.edges[i]["len"] for i in es))
            o = R.options(s, e)
            rows.append((o[-1]["length_m"] / max(o[0]["length_m"], 1) - 1, o[0]["exposure"], o[-1]["exposure"], o[-1]["unknown_ratio"], len(o) > 1))
        except NoRoute:
            nor += 1
    r = np.array(rows, float)
    has = r[:, 1] > 0
    rep = {"source": "OpenStreetMap (Geofabrik south-korea-latest), ODbL", "scope": "연구 구역 10곳 주변 합계, 개별 구역 비공개",
           "raw_edges": total, "removed_not_walkable": len(bad), "nodes": len(nodes), "edges": len(edges),
           "largest_component_share": round(len(comp) / len(G), 3), "tagged_crossings": sum(e["crossing"] for e in edges),
           "edges_with_observation_share": round(float(np.mean([e["risk"] is not None for e in edges])), 3),
           "pairs": len(rows), "no_route": nor, "reference_differs_share": round(float(r[:, 4].mean()), 3),
           "mean_detour_pct": round(float(r[:, 0].mean() * 100), 2),
           "mean_exposure_drop_pct": round(float((1 - r[has, 2] / r[has, 1]).mean() * 100), 1) if has.any() else None,
           "mean_unknown_ratio": round(float(r[:, 3].mean()), 3),
           "algorithms": {k: {"ms_p50": round(float(np.median(tm[k])), 2), "ms_p95": round(float(np.percentile(tm[k], 95)), 2),
                              "expanded_mean": round(float(np.mean(ex[k])))} for k in tm},
           "note": "지표 변화이며 실제 안전 개선이 아니다."}
    (ROOT / "data/public/osm_route_eval.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(rep, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
