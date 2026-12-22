"""보행 경로 탐색. 가상 도로망과 연구용 OSM 그래프가 같은 비용 함수를 쓴다.

비용 = 길이 × (1 + a·위험지표 + b·자료없음), 횡단 1회당 c 미터를 더한다.
자료가 없는 구간은 '위험 낮음'이 아니라 별도 부담(b)을 받는다.
"""
from __future__ import annotations

import heapq
import math
from typing import Iterable, TypedDict


class Edge(TypedDict):
    id: str
    a: str
    b: str
    len: float
    risk: float | None  # 0~1, None = 자료 없음
    crossing: bool
    walkable: bool


class NoRoute(Exception):
    """연결된 보행 경로가 없음."""


BALANCED = {"a": 2.0, "b": 0.6, "c": 25.0, "max_detour": 1.35}
SHORTEST = {"a": 0.0, "b": 0.0, "c": 0.0}


def nearest(x: float) -> int:
    """0.5는 항상 올림. Python round()의 짝수 반올림은 웹 구현과 달라 쓰지 않는다."""
    return math.floor(x + 0.5)


def cost(e: Edge, w: dict) -> float:
    if not math.isfinite(e["len"]) or e["len"] < 0:
        raise ValueError(f"잘못된 길이: {e['id']}")
    if e["risk"] is not None and not 0 <= e["risk"] <= 1:
        raise ValueError(f"위험지표 범위 오류: {e['id']}")
    pen = w["b"] if e["risk"] is None else w["a"] * e["risk"]
    return e["len"] * (1 + pen) + (w["c"] if e["crossing"] else 0)


class Graph:
    def __init__(self, nodes: dict[str, tuple[float, float]], edges: Iterable[Edge]):
        self.nodes, self.edges, self.adj = nodes, {}, {n: [] for n in nodes}
        for e in edges:
            if e["a"] not in nodes or e["b"] not in nodes:
                raise ValueError(f"없는 노드를 잇는 간선: {e['id']}")
            if e["id"] in self.edges:
                raise ValueError(f"중복 간선 id: {e['id']}")
            self.edges[e["id"]] = e
            if e["walkable"]:
                self.adj[e["a"]].append((e["b"], e["id"]))
                self.adj[e["b"]].append((e["a"], e["id"]))

    def search(self, s: str, t: str, w: dict, blocked: frozenset = frozenset(), astar: bool = False):
        """(노드 목록, 간선 목록, 확장한 노드 수). 평행 간선은 비용이 낮은 쪽을 쓴다."""
        for n in (s, t):
            if n not in self.nodes:
                raise KeyError(f"지도에 없는 지점: {n}")
        tx, ty = self.nodes[t]

        def h(n: str) -> float:  # 비용 ≥ 길이 ≥ 직선거리이므로 항상 허용 가능한 휴리스틱
            return math.hypot(self.nodes[n][0] - tx, self.nodes[n][1] - ty) if astar else 0.0

        dist, prev, done = {s: 0.0}, {}, set()
        q = [(h(s), s)]
        while q:
            _, u = heapq.heappop(q)
            if u in done:
                continue
            done.add(u)
            if u == t:
                break
            for v, eid in self.adj[u]:
                if eid in blocked or v in done:
                    continue
                d = dist[u] + cost(self.edges[eid], w)
                if d < dist.get(v, math.inf) - 1e-12:
                    dist[v], prev[v] = d, (u, eid)
                    heapq.heappush(q, (d + h(v), v))
        if t not in done:
            raise NoRoute(f"{s} → {t}")
        ns, es = [t], []
        while ns[-1] != s:
            u, eid = prev[ns[-1]]
            ns.append(u)
            es.append(eid)
        return ns[::-1], es[::-1], len(done)

    def summary(self, nodes: list[str], edges: list[str], kind: str) -> dict:
        E = [self.edges[i] for i in edges]
        L = sum(e["len"] for e in E)
        known = [e for e in E if e["risk"] is not None]
        kl = sum(e["len"] for e in known)
        return {"kind": kind, "nodes": nodes, "edges": edges, "length_m": nearest(L),
                "crossings": sum(e["crossing"] for e in E),
                "exposure": round(sum(e["len"] * e["risk"] for e in known), 1),
                "mean_risk": round(sum(e["len"] * e["risk"] for e in known) / kl, 3) if kl else None,
                "unknown_ratio": round(1 - kl / L, 3) if L else 0.0}

    def options(self, s: str, t: str, blocked: frozenset = frozenset(), w: dict = BALANCED) -> list[dict]:
        """최단 경로와 참고 경로. 참고 경로가 우회 한도를 넘으면 위험 가중을 절반씩 낮춘다."""
        n, e, _ = self.search(s, t, SHORTEST, blocked)
        out = [self.summary(n, e, "shortest")]
        a = w["a"]
        while a > 0.05:
            n2, e2, _ = self.search(s, t, {**w, "a": a}, blocked, astar=True)
            r = self.summary(n2, e2, "reference")
            if r["length_m"] <= out[0]["length_m"] * w["max_detour"] + 1:
                if e2 != e:
                    out.append(r)
                break
            a /= 2
        return out
