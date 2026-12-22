"""Open Images V7 주석에서 도로 객체 부분집합을 만든다.

- 사람·신체·얼굴·번호판 라벨이 하나라도 있는 이미지는 제외한다.
- 저장할 때 긴 변을 480px 로 줄여 세부 식별 가능성을 낮춘다.
- Open Images 'test' 분할은 학습/검증, 'validation' 분할은 최종 평가 전용이다.
  촬영자(Author)가 평가 세트와 겹치는 학습 이미지는 버린다.
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import httpx
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OI = ROOT / "data" / "raw" / "openimages"
CLASSES = ["car", "bus", "truck", "motorcycle", "bicycle", "obstacle"]
MAP = {"Car": 0, "Taxi": 0, "Van": 0, "Bus": 1, "Truck": 2, "Motorcycle": 3, "Bicycle": 4,
       "Bench": 5, "Fire hydrant": 5, "Parking meter": 5, "Waste container": 5, "Barrel": 5}
BLOCK = {"Person", "Man", "Woman", "Boy", "Girl", "Vehicle registration plate"}


def select(split: str, per_class: int, seed: int = 7) -> pd.DataFrame:
    names = pd.read_csv(OI / "oidv7-class-descriptions-boxable.csv", header=None, names=["mid", "name"])
    n = dict(names.values)
    b = pd.read_csv(OI / f"{split}-annotations-bbox.csv")
    b["name"] = b.LabelName.map(n)
    blocked = b[b.name.isin(BLOCK) | b.name.str.startswith("Human", na=False)].ImageID.unique()
    b = b[~b.ImageID.isin(blocked)]
    # 그림·실내 장면은 도로 객체 연구 목적과 달라 제외한다
    bad = b[(b.IsDepiction == 1) & b.name.isin(MAP) | (b.IsInside == 1) & b.name.isin(MAP)].ImageID.unique()
    b = b[~b.ImageID.isin(bad) & b.name.isin(MAP)].copy()
    b["cls"] = b.name.map(MAP)
    rng = np.random.default_rng(seed)
    keep: set[str] = set()
    for c in range(len(CLASSES)):
        ids = np.sort(b[b.cls == c].ImageID.unique())
        rng.shuffle(ids)
        keep.update(ids[:per_class])
    return b[b.ImageID.isin(keep)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train-per-class", type=int, default=450)
    ap.add_argument("--eval-per-class", type=int, default=120)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    out = {}
    for split, k in (("test", a.train_per_class), ("validation", a.eval_per_class)):
        meta = pd.read_csv(OI / f"{split}-images-with-rotation.csv",
                           usecols=["ImageID", "License", "Author", "OriginalLandingURL", "Rotation"])
        b = select(split, k)
        meta = meta[meta.ImageID.isin(b.ImageID)].fillna({"Rotation": 0})
        meta = meta[(meta.Rotation == 0) & meta.License.str.contains("/by/2.0")]
        out[split] = (b, meta)
    ev_auth = set(out["validation"][1].Author.dropna())
    b, m = out["test"]
    out["test"] = (b, m[~m.Author.isin(ev_auth)])
    for split, (b, m) in out.items():
        b = b[b.ImageID.isin(m.ImageID)]
        print(split, "images", len(m), "authors", m.Author.nunique(),
              "boxes", {CLASSES[c]: int(v) for c, v in b.cls.value_counts().sort_index().items()})
        if a.dry:
            continue
        d = OI / split
        d.mkdir(exist_ok=True)

        def dl(i: str) -> bool:
            p = d / f"{i}.jpg"
            if p.exists():
                return True
            try:
                r = client.get(f"https://open-images-dataset.s3.amazonaws.com/{split}/{i}.jpg")
                im = cv2.imdecode(np.frombuffer(r.content, np.uint8), 1)
                s = 480 / max(im.shape[:2])
                im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else im
                return cv2.imwrite(str(p), im, [1, 88])
            except Exception:
                return False

        with httpx.Client(timeout=20) as client, ThreadPoolExecutor(16) as ex:
            ok = dict(zip(m.ImageID, ex.map(dl, m.ImageID)))
        items = []
        for i, g in b[b.ImageID.map(ok)].groupby("ImageID"):
            items.append({"id": i, "boxes": g[["XMin", "YMin", "XMax", "YMax"]].round(5).values.tolist(),
                          "cls": g.cls.tolist(), "crowd": g.IsGroupOf.clip(0).tolist()})
        (OI / f"{split}.json").write_text(json.dumps(items))
        m.to_csv(OI / f"{split}_attribution.csv", index=False)
        print(split, "downloaded", sum(ok.values()), "failed", len(ok) - sum(ok.values()))


if __name__ == "__main__":
    main()
