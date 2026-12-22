"""웹(TypeScript) 경로 구현과 비교할 정답을 Python 구현으로 만든다."""
import json
import random
from pathlib import Path

from .routing import Graph, NoRoute

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    t = json.loads((ROOT / "web/src/data/town.json").read_text("utf-8"))
    g = Graph({k: tuple(v) for k, v in t["nodes"].items()}, t["edges"])
    r, out = random.Random(5), []
    pairs = [("n10", p["node"]) for k, p in t["places"].items() if k != "school"]
    pairs += [tuple(r.sample(sorted(g.nodes), 2)) for _ in range(60)]
    for a, b in pairs:
        try:
            out.append({"a": a, "b": b, "options": g.options(a, b)})
        except NoRoute:
            out.append({"a": a, "b": b, "options": None})
    (ROOT / "web/src/routing.fixture.json").write_text(json.dumps(out, separators=(",", ":")))
    print(len(out), "pairs,", sum(o["options"] is None for o in out), "without route")


if __name__ == "__main__":
    main()
