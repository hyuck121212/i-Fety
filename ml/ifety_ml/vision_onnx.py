"""D-FINE 계열을 ONNX 로 내보내고 onnxruntime 으로 평가한다.

이미지마다 예측을 바로 파일에 덧붙여 중간에 멈춰도 이어서 돌고, --shard 로 나눠 돌릴 수 있다.

python -m ifety_ml.vision_onnx export --weights coco|best --size 640
python -m ifety_ml.vision_onnx predict --name dfine_coco_640 [--seconds 60] [--degrade blur]
python -m ifety_ml.vision_onnx score --name dfine_coco_640
"""
from __future__ import annotations

import argparse
import json
import time

import cv2
import numpy as np

from .vision_base import NAME2CLS, RUNS
from .vision_data import CLASSES
from .vision_eval import coco_eval, degrade, image, items, operating_point


def export(weights: str, size: int) -> None:
    import torch
    if weights == "coco":
        from transformers import DFineForObjectDetection
        m = DFineForObjectDetection.from_pretrained("ustc-community/dfine-nano-coco")
        cols = [[int(i) for i, n in m.config.id2label.items() if NAME2CLS.get(n) == c] for c in range(len(CLASSES))]
    else:
        from .vision_train import build
        m = build()
        m.load_state_dict(torch.load(RUNS / "dfine_best.pt", weights_only=True))
        cols = None

    class Wrap(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.m = m.eval()

        def forward(self, x):
            o = self.m(pixel_values=x)
            p = o.logits.sigmoid()
            if cols:
                p = torch.stack([p[..., c].amax(-1) for c in cols], -1)
            return p, o.pred_boxes

    out = RUNS / f"dfine_{weights}_{size}.onnx"
    with torch.inference_mode():
        torch.onnx.export(Wrap().eval(), (torch.rand(1, 3, size, size),), str(out), input_names=["x"],
                          output_names=["scores", "boxes"], opset_version=17, dynamo=False)
    print(out.name, round(out.stat().st_size / 1e6, 1), "MB")


def session(path, threads: int = 4):
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = threads
    return ort.InferenceSession(str(path), o, providers=["CPUExecutionProvider"])


def infer(s, im: np.ndarray, floor: float = .01):
    n = s.get_inputs()[0].shape[2]
    x = cv2.resize(im, (n, n)).transpose(2, 0, 1)[None].astype(np.float32) / 255
    p, b = s.run(None, {"x": x})
    p, b = p[0], b[0]
    sc, c = p.max(1), p.argmax(1)
    k = sc > floor
    b = np.clip(np.c_[b[:, :2] - b[:, 2:] / 2, b[:, :2] + b[:, 2:] / 2], 0, 1)
    return b[k], sc[k], c[k]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["export", "predict", "score"])
    ap.add_argument("--weights", default="coco")
    ap.add_argument("--size", type=int, default=640)
    ap.add_argument("--name")
    ap.add_argument("--degrade", default="")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    if a.cmd == "export":
        return export(a.weights, a.size)
    tag = a.name + (f"_{a.degrade}" if a.degrade else "")
    f = RUNS / f"pred_{tag}.jsonl"
    its = items("validation")[:a.limit]
    done = {json.loads(line)["id"] for line in f.read_text().splitlines()} if f.exists() else set()
    if a.cmd == "predict":
        s, t0 = session(RUNS / f"{a.name}.onnx"), time.time()
        with f.open("a") as w:
            for n, it in enumerate(its):
                if it["id"] in done:
                    continue
                if time.time() - t0 > a.seconds:
                    break
                im = degrade(image("validation", it["id"]), a.degrade, n)
                t = time.perf_counter()
                b, sc, c = infer(s, im)
                ms = (time.perf_counter() - t) * 1000
                done.add(it["id"])
                w.write(json.dumps({"id": it["id"], "wh": im.shape[1::-1], "ms": round(ms, 1), "b": b.round(4).tolist(),
                                    "s": sc.round(4).tolist(), "c": c.tolist()}) + "\n")
        print(tag, len(done), "/", len(its), f"{time.time() - t0:.0f}s")
        return None
    R = {r["id"]: r for r in map(json.loads, f.read_text().splitlines())}
    if miss := len(its) - len(R.keys() & {i["id"] for i in its}):
        raise SystemExit(f"{tag}: 아직 {miss}장 남음")
    P = {i: (np.array(r["b"]).reshape(-1, 4), np.array(r["s"]), np.array(r["c"])) for i, r in R.items()}
    ms = [r["ms"] for r in R.values()]
    r = coco_eval(its, {i: v["wh"] for i, v in R.items()}, P) | {
        "images": len(its), "cpu_ms_p50": round(float(np.percentile(ms, 50)), 1), "cpu_ms_p95": round(float(np.percentile(ms, 95)), 1),
        "threads": 4, "at_0.4": operating_point(its, P, .4)}
    (RUNS / f"score_{tag}.json").write_text(json.dumps(r, indent=1))
    print(tag, {k: v for k, v in r.items() if k != "at_0.4"})


if __name__ == "__main__":
    main()
