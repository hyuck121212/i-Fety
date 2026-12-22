"""Geofabrik 대한민국 추출본에서 연구 대상 구역 주변의 highway 만 잘라 OSM XML로 저장한다(ODbL)."""
import sqlite3
from pathlib import Path

import osmium
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "data/raw/osm/south-korea.osm.pbf"
OUT = ROOT / "data/private/daegu_walk.osm"
PAD = 0.008  # 약 800m


def main() -> None:
    with sqlite3.connect(ROOT / "data/private/research.sqlite") as con:
        z = pd.read_sql("SELECT school, min(lat0) a, max(lat0) b, min(lon0) c, max(lon0) d FROM observations GROUP BY 1", con)
    box = [(r.a - PAD, r.b + PAD, r.c - PAD, r.d + PAD) for r in z.itertuples()]
    OUT.unlink(missing_ok=True)
    nodes: dict[int, tuple] = {}
    ways = []
    fp = osmium.FileProcessor(str(SRC)).with_locations().with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))\
        .with_filter(osmium.filter.KeyFilter("highway"))
    for w in fp:
        try:
            p = w.nodes[0].location
            if not (35.7 < p.lat < 36.0 and 128.4 < p.lon < 128.8):
                continue
            pts = [(n.ref, n.location.lon, n.location.lat) for n in w.nodes]
        except osmium.InvalidLocationError:
            continue
        if any(a < la < b and c < lo < d for _, lo, la in pts for a, b, c, d in box):
            nodes.update({i: (lo, la) for i, lo, la in pts})
            ways.append((w.id, [i for i, _, _ in pts], dict(w.tags)))
    with osmium.SimpleWriter(str(OUT)) as wr:
        for i in sorted(nodes):
            wr.add_node(osmium.osm.mutable.Node(id=i, location=nodes[i], version=1, visible=True))
        for i, refs, tags in sorted(ways, key=lambda x: x[0]):
            wr.add_way(osmium.osm.mutable.Way(id=i, nodes=refs, tags=tags, version=1, visible=True))
    print("ways", len(ways), "nodes", len(nodes))


if __name__ == "__main__":
    main()
