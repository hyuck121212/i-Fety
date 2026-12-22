"""가상 순찰 순서 최적화. 제한시간 안에서 우선도 합을 최대로 하는 방문 순서를 찾는다(시뮬레이션 전용)."""
from __future__ import annotations

import numpy as np


def travel(points: np.ndarray, speed: float = 4.0) -> np.ndarray:
    d = np.hypot(*(points[:, None] - points[None]).transpose(2, 0, 1))
    return np.rint(d / speed).astype(int)


def used(T, order, stay) -> int:
    p = [0, *order, 0]
    return int(sum(T[a, b] for a, b in zip(p, p[1:])) + stay * len(order))


def greedy(T: np.ndarray, prio: np.ndarray, budget: int, stay: int) -> list[int]:
    """0번은 출발지. 우선도/추가시간이 가장 큰 지점을 차례로 고른다."""
    order: list[int] = []
    left = set(range(1, len(T)))
    while left:
        cand = [(prio[i] / (used(T, order + [i], stay) - used(T, order, stay) + 1e-9), i) for i in left
                if used(T, order + [i], stay) <= budget]
        if not cand:
            break
        i = max(cand)[1]
        order.append(i)
        left.remove(i)
    return order


def ortools(T: np.ndarray, prio: np.ndarray, budget: int, stay: int, ms: int = 200) -> list[int]:
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2 as en
    m = pywrapcp.RoutingIndexManager(len(T), 1, 0)
    r = pywrapcp.RoutingModel(m)
    cb = r.RegisterTransitCallback(lambda a, b: int(T[m.IndexToNode(a), m.IndexToNode(b)] + (stay if m.IndexToNode(a) else 0)))
    r.SetArcCostEvaluatorOfAllVehicles(cb)
    r.AddDimension(cb, 0, budget, True, "time")
    for i in range(1, len(T)):
        r.AddDisjunction([m.NodeToIndex(i)], int(prio[i] * 1_000_000))
    p = pywrapcp.DefaultRoutingSearchParameters()
    p.first_solution_strategy = en.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    p.local_search_metaheuristic = en.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    p.time_limit.FromMilliseconds(ms)
    s = r.SolveWithParameters(p)
    out, i = [], s.Value(r.NextVar(r.Start(0)))
    while not r.IsEnd(i):
        out.append(m.IndexToNode(i))
        i = s.Value(r.NextVar(i))
    return out


def compare(n_inst: int = 60, seed: int = 0) -> dict:
    rng, rows = np.random.default_rng(seed), []
    for _ in range(n_inst):
        n = int(rng.integers(8, 16))
        T = travel(rng.uniform(0, 900, (n + 1, 2)))
        pr = np.r_[0, rng.uniform(.1, 1, n)]
        res = []
        for f in (greedy, ortools):
            o = f(T, pr, 900, 60)
            assert used(T, o, 60) <= 900 and len(set(o)) == len(o)
            res.append(pr[o].sum())
        rows.append(res)
    g, o = np.array(rows).T
    return {"instances": n_inst, "budget_s": 900, "greedy_mean": round(float(g.mean()), 3),
            "ortools_mean": round(float(o.mean()), 3), "gain_pct": round(float((o / g - 1).mean() * 100), 1),
            "ortools_better": int((o > g + 1e-9).sum()), "greedy_better": int((g > o + 1e-9).sum())}
