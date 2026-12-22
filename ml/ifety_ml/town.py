"""완전 가상의 '빙하마을' 도로망·관측·모델을 만들어 웹 데모와 서버가 함께 쓰는 파일로 내보낸다.

실제 지도, 학교, 구간, 관측 행은 쓰지 않는다. 공개 집계(도시 전체 평균)만 가상 관측의 평균 수준으로 참고한다.
"""
from __future__ import annotations

import json
from pathlib import Path

from .risk import GRID, SEED, Det, F

import joblib
import numpy as np

from .patrol import compare, greedy, ortools, travel, used
from .routing import BALANCED, SHORTEST, Graph, NoRoute

ROOT = Path(__file__).resolve().parents[2]
PUB = ROOT / "data/public"
COLS, ROWS = 8, 6
PLACES = {"school": ("펭귄초등학교", "n10"), "home": ("우리 집", "n46"), "library": ("얼음도서관", "n7"),
          "grandma": ("할머니 댁", "n40"), "island": ("섬 정류장", "island")}


def build_graph(rng):
    nodes = {}
    for r in range(ROWS):
        for c in range(COLS):
            jx, jy = rng.uniform(-22, 22, 2)
            nodes[f"n{r * COLS + c}"] = (round(70 + c * 122 + jx, 1), round(60 + r * 112 + jy, 1))
    nodes["island"] = (1010.0, 620.0)
    pairs = [(r * COLS + c, r * COLS + c + 1) for r in range(ROWS) for c in range(COLS - 1)]
    pairs += [(r * COLS + c, (r + 1) * COLS + c) for r in range(ROWS - 1) for c in range(COLS)]
    drop = {pairs[i] for i in rng.choice(len(pairs), 13, replace=False)}
    edges = []
    for k, (a, b) in enumerate(p for p in pairs if p not in drop):
        A, B = nodes[f"n{a}"], nodes[f"n{b}"]
        main = (a // COLS == 2 and b // COLS == 2) or (a % COLS == 4 and b % COLS == 4)
        cross = (a // COLS, b // COLS) in ((2, 3), (1, 2)) or {a % COLS, b % COLS} in ({3, 4}, {4, 5})
        edges.append({"id": f"e{k}", "a": f"n{a}", "b": f"n{b}", "len": round(float(np.hypot(A[0] - B[0], A[1] - B[1])), 1),
                      "kind": "main" if main else "alley", "crossing": bool(cross and not main), "walkable": True})
    edges[int(rng.integers(len(edges)))]["walkable"] = False
    return nodes, edges


def observe(mean, n, rng, boost=None):
    lam = mean * rng.gamma(2.5, 1 / 2.5, (n, len(F)))
    if boost is not None:
        lam = lam * boost
    return rng.poisson(lam).astype(float)


def explain(det: Det, P: np.ndarray, med: np.ndarray, typical: np.ndarray) -> list[dict]:
    """관측마다 항목 하나를 중앙값으로 되돌려 점수가 내려간 정도를 평균한다(기여이며 원인이 아님).

    평균이 평소보다 뚜렷하게 많은 항목만 보여준다.
    """
    P = np.atleast_2d(P)
    base, m = det.score(P), P.mean(0)
    g = np.zeros(len(F))
    for j in range(len(F)):
        Q = P.copy()
        Q[:, j] = med[j]
        g[j] = max(0.0, float((base - det.score(Q)).mean()))
    t = g.sum() or 1
    return [{"feature": F[j], "share": round(g[j] / t, 2), "value": round(float(m[j]), 1), "typical": round(float(typical[j]), 1)}
            for j in np.argsort(g)[::-1] if g[j] > 0 and m[j] > typical[j] * 1.2 and m[j] - typical[j] >= .3][:3]


def main() -> None:
    rng = np.random.default_rng(SEED)
    ev = json.loads((PUB / "risk_eval.json").read_text("utf-8"))
    agg = json.loads((PUB / "daegu_aggregate.json").read_text("utf-8"))
    mean = np.array([agg["overall"][f] for f in F])
    params = {k: tuple(v) if isinstance(v, list) else v for k, v in ev["models"][0]["params"].items()}
    X = observe(mean, 4000, rng)
    det = Det(ev["selected"], **params).fit(X)
    ref = np.sort(det.score(X))
    med = np.median(X, axis=0)
    nodes, edges = build_graph(rng)
    profiles = [("traffic", ("car", "truck")), ("two_wheel", ("motorcycle", "bicycle", "pm")), ("obstacle", ("obstacle", "signboard", "heavy"))]
    for e in edges:
        if rng.random() < .15:
            e |= {"risk": None, "passes": 0}
            continue
        boost = np.ones(len(F))
        if rng.random() < (.45 if e["kind"] == "main" else .22):
            _, fs = profiles[int(rng.integers(3))]
            boost[[F.index(f) for f in fs]] = rng.uniform(2.0, 3.6)
        n = int(rng.integers(12, 40))
        P = observe(mean, n, rng, boost)
        pct = np.searchsorted(ref, det.score(P)) / len(ref)
        e |= {"risk": round(float(pct.mean()), 3), "passes": n, "mean": {f: round(float(v), 1) for f, v in zip(F, P.mean(0))},
              "why": explain(det, P, med, X.mean(0))}
    G = Graph(nodes, edges)
    top = sorted((e for e in edges if e["risk"] is not None), key=lambda e: -e["risk"])[:9]
    pos = np.array([nodes[PLACES["school"][1]]] + [np.mean([nodes[e["a"]], nodes[e["b"]]], 0) for e in top])
    T, pr = travel(pos), np.array([0] + [e["risk"] for e in top])
    plan = {}
    for name, f in (("greedy", greedy), ("ortools", ortools)):
        o = f(T, pr, 600, 45)
        plan[name] = {"order": [top[i - 1]["id"] for i in o], "time_s": used(T, o, 45), "priority": round(float(pr[o].sum()), 3)}
    town = {"name": "빙하마을", "fictional": True, "width": 1060, "height": 700,
            "nodes": nodes, "edges": edges, "places": {k: {"label": a, "node": b} for k, (a, b) in PLACES.items()},
            "weights": {"reference": BALANCED, "shortest": SHORTEST},
            "features": agg["labels"], "typical": {f: round(float(m)) for f, m in zip(F, X.mean(0))},
            "model": {"kind": ev["selected"], "trained_on": "가상 관측 4,000건", "seed": SEED},
            "patrol": {"budget_s": 600, "stay_s": 45, "speed_mps": 4.0, "plans": plan}}
    (ROOT / "web/src/data/town.json").write_text(json.dumps(town, ensure_ascii=False, separators=(",", ":")), "utf-8")
    joblib.dump({"det": det, "ref": ref, "median": med, "typical": X.mean(0), "features": F}, ROOT / "artifacts/public/risk_demo.joblib", compress=3)
    res, waits = [], 0
    ids = [n for n in nodes if n != "island"]
    for a in ids:
        for b in ids:
            if a < b:
                try:
                    o = G.options(a, b)
                    res.append((o[0], o[-1]))
                except NoRoute:
                    waits += 1
    d = np.array([[r["length_m"] / s["length_m"] - 1, 1 - r["exposure"] / s["exposure"] if s["exposure"] else 0] for s, r in res])
    rep = {"graph": "가상 빙하마을", "pairs": len(res), "no_route_pairs": waits, "reference_differs": int(sum(s["edges"] != r["edges"] for s, r in res)),
           "mean_detour_pct": round(float(d[:, 0].mean() * 100), 1), "mean_exposure_drop_pct": round(float(d[:, 1].mean() * 100), 1),
           "max_detour_pct": round(float(d[:, 0].max() * 100), 1), "patrol": compare()}
    (PUB / "town_eval.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(rep, ensure_ascii=False), plan)
    for k, (_, n) in PLACES.items():
        if k not in ("school",):
            try:
                print(k, [(o["kind"], o["length_m"], o["exposure"], o["crossings"], o["unknown_ratio"]) for o in G.options(PLACES["school"][1], n)])
            except NoRoute:
                print(k, "경로 없음")


if __name__ == "__main__":
    main()
