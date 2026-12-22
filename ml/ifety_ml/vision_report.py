"""객체 검출 비교의 마무리: 지연 시간 측정, 공개용 결과 파일, 앱에 넣을 예시 사진.

python -m ifety_ml.vision_report latency   모델을 번갈아 돌려 같은 조건에서 시간을 잰다
python -m ifety_ml.vision_report write --app dfine_best_448
"""
from __future__ import annotations

import argparse
import json
import time

import cv2
import numpy as np
import pandas as pd

from .vision_base import RUNS, yolox_nano
from .vision_data import CLASSES, OI, ROOT
from .vision_eval import image, items
from .vision_onnx import infer, session

# 사람과 읽을 수 있는 번호판이 없는지 눈으로 확인한 평가용 사진. 값은 한 번 더 흐리게 할 영역(정규화 좌표)
SHOTS = {"80d95b": [(.565, .80, .635, .89)], "541422": [], "0a7f4d": [], "29666e": [], "0b1e7c": []}
ONNX = ["dfine_coco_640", "dfine_coco_448", "dfine_best_448", "dfine_best_640"]


def iou(a, b) -> float:
    i = np.prod(np.clip(np.minimum(a[2:], b[2:]) - np.maximum(a[:2], b[:2]), 0, None))
    return float(i / (np.prod(a[2:] - a[:2]) + np.prod(b[2:] - b[:2]) - i))


def latency() -> None:
    fs = {"yolox_nano_416": yolox_nano()}
    for n in ONNX:
        if (RUNS / f"{n}.onnx").exists():
            s = session(RUNS / f"{n}.onnx")
            fs[n] = lambda im, s=s: infer(s, im)
    ims = [image("validation", it["id"]) for it in items("validation")[:43]]
    ts = {n: [] for n in fs}
    t0 = time.time()
    for k, im in enumerate(ims):
        for n in list(fs)[k % len(fs):] + list(fs)[:k % len(fs)]:
            t = time.perf_counter()
            fs[n](im)
            ts[n].append((time.perf_counter() - t) * 1000)
        if time.time() - t0 > 60:
            break
    r = {n: {"images": len(v) - 3, "p50": round(float(np.percentile(v[3:], 50)), 1), "min": round(min(v[3:]), 1)} for n, v in ts.items()}
    (RUNS / "latency.json").write_text(json.dumps(r, indent=1))
    print(r)


def write(app: str) -> None:
    load = lambda n: json.loads((RUNS / f"{n}.json").read_text())  # noqa: E731
    out = {"eval_images": len(items("validation")), "train_images": len(items("test")), "classes": CLASSES,
           "split": "학습과 평가의 촬영자가 겹치지 않음. 평가 사진은 모델 선택에 쓰지 않음",
           "app_model": app, "training": load("train_log"), "latency_ms_4threads_shared_cpu": load("latency"), "models": {}}
    for n in ("base_yolox_nano", "base_ssdlite", "base_dfine_n"):
        out["models"][n] = {k: v for k, v in load(n).items() if not k.startswith("cpu_") and k != "threads"}
    for f in sorted(RUNS.glob("score_*.json")):
        out["models"][f.stem[6:]] = {k: v for k, v in load(f.stem).items() if not k.startswith("cpu_") and k != "threads"}
    (ROOT / "data/public/vision_eval.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf8")

    at = pd.read_csv(OI / "validation_attribution.csv").set_index("ImageID")
    s = session(RUNS / f"{app}.onnx")
    dst = ROOT / "web/public/vision"
    dst.mkdir(parents=True, exist_ok=True)
    res = []
    for p, blur in SHOTS.items():
        i = next(it["id"] for it in items("validation") if it["id"].startswith(p))
        im = image("validation", i)
        h, w = im.shape[:2]
        for x0, y0, x1, y1 in blur:
            a, b, c, d = int(y0 * h), int(y1 * h), int(x0 * w), int(x1 * w)
            im[a:b, c:d] = cv2.blur(im[a:b, c:d], (15, 15))
        b, sc, c = infer(s, im, .4)
        o = []  # 화면에서는 한 물체에 겹친 상자 가운데 점수가 가장 높은 것만 남긴다(평가 수치에는 적용하지 않음)
        for j in np.argsort(-sc):
            if all(iou(b[j], b[k]) < .8 for k in o):
                o.append(j)
        cv2.imwrite(str(dst / f"{i}.jpg"), im[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 82])
        res.append({"src": f"{i}.jpg", "w": w, "h": h, "credit": str(at.Author[i]), "url": at.OriginalLandingURL[i],
                    "license_url": at.License[i], "edit": "크기를 줄이고 번호판을 흐리게 함" if blur else "크기 줄임",
                    "dets": [{"box": [round(float(v), 1) for v in b[j] * [w, h, w, h]], "cls": CLASSES[c[j]], "score": round(float(sc[j]), 2)} for j in o]})
        print(i, [(d["cls"], d["score"]) for d in res[-1]["dets"]])
    (ROOT / "web/src/data/vision.json").write_text(json.dumps({"samples": res}, ensure_ascii=False, indent=1) + "\n", encoding="utf8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["latency", "write"])
    ap.add_argument("--app", default="dfine_best_448")
    a = ap.parse_args()
    latency() if a.cmd == "latency" else write(a.app)
