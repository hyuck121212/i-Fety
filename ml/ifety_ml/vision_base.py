"""공개 사전학습 검출기를 그대로 돌려 기준선을 잰다. 80개 COCO 클래스를 6개로 묶는다.

실행: python -m ifety_ml.vision_base --model yolox_nano|dfine_n|ssdlite [--limit 468]
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np
import torch

from .vision_data import CLASSES, ROOT
from .vision_eval import coco_eval, image, items, operating_point

NAME2CLS = {"car": 0, "bus": 1, "truck": 2, "motorcycle": 3, "motorbike": 3, "bicycle": 4,
            "bench": 5, "fire hydrant": 5, "parking meter": 5}
# YOLOX(COCO 80 연속 번호) 순서
COCO80 = {1: 4, 2: 0, 3: 3, 5: 1, 7: 2, 10: 5, 12: 5, 13: 5}
RUNS = ROOT / "ml/runs/vision"


def yolox_nano():
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = 4
    s = ort.InferenceSession(str(ROOT / "ml/runs/weights/yolox_nano.onnx"), o)
    n = s.get_inputs()[0].shape[2]
    grids, st = [], []
    for k in (8, 16, 32):
        g = n // k
        yy, xx = np.meshgrid(np.arange(g), np.arange(g), indexing="ij")
        grids.append(np.stack([xx, yy], -1).reshape(-1, 2))
        st.append(np.full((g * g, 1), k))
    G, S = np.concatenate(grids), np.concatenate(st)

    def f(im):
        h, w = im.shape[:2]
        r = n / max(h, w)
        c = np.full((n, n, 3), 114, np.uint8)
        x = cv2.resize(im[:, :, ::-1], (int(w * r), int(h * r)))
        c[:x.shape[0], :x.shape[1]] = x
        o = s.run(None, {s.get_inputs()[0].name: c.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
        xy, wh = (o[:, :2] + G) * S / r, np.exp(o[:, 2:4]) * S / r
        sc = o[:, 4:5] * o[:, 5:]
        m = np.zeros((len(o), 6))
        for a, b in COCO80.items():
            m[:, b] = np.maximum(m[:, b], sc[:, a])
        cl, p = m.argmax(1), m.max(1)
        k = p > .01
        b = np.c_[xy - wh / 2, xy + wh / 2][k]
        p, cl = p[k], cl[k]
        keep = [i for c in np.unique(cl) for i in np.flatnonzero(cl == c)[
            np.array(cv2.dnn.NMSBoxes(np.c_[b[cl == c][:, :2], b[cl == c][:, 2:] - b[cl == c][:, :2]].tolist(),
                                      p[cl == c].tolist(), .01, .65)).ravel().astype(int)]]
        return b[keep] / [w, h, w, h], p[keep], cl[keep]
    return f


def dfine_n():
    from transformers import AutoImageProcessor, DFineForObjectDetection
    m = DFineForObjectDetection.from_pretrained("ustc-community/dfine-nano-coco").eval()
    lut = torch.full((len(m.config.id2label),), -1)
    for i, nme in m.config.id2label.items():
        lut[int(i)] = NAME2CLS.get(nme, -1)

    @torch.inference_mode()
    def f(im):
        x = torch.from_numpy(cv2.resize(im, (640, 640))).permute(2, 0, 1)[None].float() / 255
        o = m(pixel_values=x)
        p = o.logits[0].sigmoid()
        q = torch.stack([p[:, lut == c].max(1)[0] for c in range(6)], 1)
        s, c = q.max(1)
        b = o.pred_boxes[0]
        b = torch.cat([b[:, :2] - b[:, 2:] / 2, b[:, :2] + b[:, 2:] / 2], 1)
        k = s > .01
        return b[k].numpy(), s[k].numpy(), c[k].numpy()
    return f


def ssdlite():
    from torchvision.models.detection import SSDLite320_MobileNet_V3_Large_Weights as W, ssdlite320_mobilenet_v3_large
    m = ssdlite320_mobilenet_v3_large(weights=W.COCO_V1).eval()
    cat = W.COCO_V1.meta["categories"]

    @torch.inference_mode()
    def f(im):
        o = m([torch.from_numpy(im).permute(2, 0, 1).float() / 255])[0]
        c = np.array([NAME2CLS.get(cat[i], -1) for i in o["labels"]])
        k = c >= 0
        h, w = im.shape[:2]
        return o["boxes"].numpy()[k] / [w, h, w, h], o["scores"].numpy()[k], c[k]
    return f


def bench(f, its, split="validation", tf=None) -> dict:
    preds, sizes, ts = {}, {}, []
    for n, it in enumerate(its):
        im = image(split, it["id"])
        im = tf(im, n) if tf else im
        t = time.perf_counter()
        preds[it["id"]] = f(im)
        ts.append((time.perf_counter() - t) * 1000)
        sizes[it["id"]] = im.shape[1::-1]
    r = coco_eval(its, sizes, preds)
    r |= {"images": len(its), "cpu_ms_p50": round(float(np.percentile(ts[3:], 50)), 1),
          "cpu_ms_p95": round(float(np.percentile(ts[3:], 95)), 1), "threads": torch.get_num_threads(),
          "at_0.4": operating_point(its, preds, .4)}
    return r


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    torch.set_num_threads(4)
    r = bench(globals()[a.model](), items("validation")[:a.limit])
    RUNS.mkdir(parents=True, exist_ok=True)
    if not a.limit:
        (RUNS / f"base_{a.model}.json").write_text(json.dumps(r, indent=1))
    print(a.model, {k: v for k, v in r.items() if k != "at_0.4"})


if __name__ == "__main__":
    main()
