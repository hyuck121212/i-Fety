"""COCO 방식(mAP50, mAP50:95) 평가와 입력 열화(흐림·역광·부분 가림) 도구."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import cv2
import numpy as np
from pycocotools.coco import COCO
from pycocotools.cocoeval import COCOeval

from .vision_data import CLASSES, OI


def items(split: str) -> list[dict]:
    return json.loads((OI / f"{split}.json").read_text())


def image(split: str, i: str) -> np.ndarray:
    return cv2.imread(str(OI / split / f"{i}.jpg"))[:, :, ::-1].copy()


def degrade(im: np.ndarray, kind: str, seed: int) -> np.ndarray:
    r = np.random.default_rng(seed)
    if kind == "blur":
        k = np.zeros((9, 9), np.float32)
        k[4] = 1 / 9
        return cv2.filter2D(im, -1, k)
    if kind == "backlight":
        x = np.linspace(0, 1, im.shape[1])[None, :, None]
        x = x if r.random() < .5 else 1 - x
        return np.clip(im * .45 + 190 * x**2, 0, 255).astype(np.uint8)
    if kind == "occlusion":
        im, (h, w) = im.copy(), im.shape[:2]
        for _ in range(4):
            a, b = int(r.integers(0, h * .8)), int(r.integers(0, w * .8))
            im[a:a + h // 5, b:b + w // 6] = 127
        return im
    return im


def coco_eval(gt_items: list[dict], sizes: dict, preds: dict[str, tuple]) -> dict:
    """preds[id] = (xyxy 정규화, 점수, 클래스)"""
    ims, anns, res = [], [], []
    for n, it in enumerate(gt_items, 1):
        w, h = sizes[it["id"]]
        ims.append({"id": n, "width": w, "height": h})
        for b, c, g in zip(it["boxes"], it["cls"], it["crowd"]):
            x, y, bw, bh = b[0] * w, b[1] * h, (b[2] - b[0]) * w, (b[3] - b[1]) * h
            anns.append({"id": len(anns) + 1, "image_id": n, "category_id": c, "bbox": [x, y, bw, bh],
                         "area": bw * bh, "iscrowd": int(g)})
        for b, s, c in zip(*preds[it["id"]]):
            res.append({"image_id": n, "category_id": int(c), "score": float(s),
                        "bbox": [b[0] * w, b[1] * h, (b[2] - b[0]) * w, (b[3] - b[1]) * h]})
    with contextlib.redirect_stdout(io.StringIO()):
        gt = COCO()
        gt.dataset = {"images": ims, "annotations": anns, "categories": [{"id": i, "name": c} for i, c in enumerate(CLASSES)]}
        gt.createIndex()
        ev = COCOeval(gt, gt.loadRes(res), "bbox")
        ev.evaluate()
        ev.accumulate()
        ev.summarize()
    P = ev.eval["precision"][:, :, :, 0, 2]  # iou, recall, class
    per = {}
    for i, c in enumerate(CLASSES):
        v = P[:, :, i]
        per[c] = {"ap50": round(float(v[0][v[0] > -1].mean()), 3), "ap": round(float(v[v > -1].mean()), 3)}
    return {"map50": round(float(ev.stats[1]), 4), "map50_95": round(float(ev.stats[0]), 4), "per_class": per}


def operating_point(gt_items, preds, thr: float, iou: float = .5) -> dict:
    """임계값 하나에서 클래스별 정밀도·재현율·FP·FN. 군집 상자에만 겹친 예측은 세지 않는다."""
    n = {c: [0, 0, 0] for c in range(len(CLASSES))}
    for it in gt_items:
        B, C, K = np.array(it["boxes"]), np.array(it["cls"]), np.array(it["crowd"], bool)
        used = np.zeros(len(B), bool)
        pb, ps, pc = preds[it["id"]]
        for j in np.argsort(-np.asarray(ps)):
            if ps[j] < thr:
                break
            c, b = int(pc[j]), pb[j]
            lt, rb = np.maximum(B[:, :2], b[:2]), np.minimum(B[:, 2:], b[2:])
            inter = np.prod(np.clip(rb - lt, 0, None), 1)
            u = np.prod(B[:, 2:] - B[:, :2], 1) + np.prod(np.subtract(b[2:], b[:2])) - inter
            v = np.where(C == c, inter / np.maximum(u, 1e-9), 0)
            free = np.where(used | K, 0, v)
            if free.max() >= iou:
                used[free.argmax()] = True
                n[c][0] += 1
            elif not (K & (C == c) & (inter > 0)).any():
                n[c][1] += 1
        for c in C[~used & ~K]:
            n[int(c)][2] += 1
    return {CLASSES[c]: {"tp": t, "fp": f, "fn": m, "precision": round(t / max(t + f, 1), 3),
                         "recall": round(t / max(t + m, 1), 3)} for c, (t, f, m) in n.items()}
