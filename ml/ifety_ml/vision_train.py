"""D-FINE-N 을 도로 객체 6종으로 미세조정한다(CPU, 시간 제한, 이어하기 지원).

- COCO 80종 분류층에서 대응하는 행을 가져와 6종 분류층을 초기화한다.
- 학습용 이미지의 10%(촬영자 단위)를 떼어 모델 선택에 쓰고, 최종 평가 세트는 학습 중 보지 않는다.

실행: python -m ifety_ml.vision_train --minutes 20   (다시 실행하면 이어서 학습)
"""
from __future__ import annotations

import argparse
import json
import math
import time
import zlib

import cv2
import numpy as np
import pandas as pd
import torch
from torch import nn

from .vision_base import NAME2CLS, RUNS, bench
from .vision_data import CLASSES, OI
from .vision_eval import image, items

SIZE = 448
CKPT = RUNS / "dfine_ft.pt"


def build() -> nn.Module:
    from transformers import DFineForObjectDetection
    m = DFineForObjectDetection.from_pretrained("ustc-community/dfine-nano-coco")
    src = [[] for _ in CLASSES]
    for i, n in m.config.id2label.items():
        if n in NAME2CLS:
            src[NAME2CLS[n]].append(int(i))
    k = len(m.config.id2label)
    seen: dict[int, nn.Module] = {}
    for mod in list(m.modules()):
        for name, ch in list(mod.named_children()):
            if isinstance(ch, nn.Linear) and ch.out_features == k:
                if id(ch) not in seen:
                    new = nn.Linear(ch.in_features, len(CLASSES))
                    with torch.no_grad():
                        new.weight.copy_(torch.stack([ch.weight[s].mean(0) for s in src]))
                        new.bias.copy_(torch.stack([ch.bias[s].mean() for s in src]))
                    seen[id(ch)] = new
                setattr(mod, name, seen[id(ch)])
            elif isinstance(ch, nn.Embedding) and ch.num_embeddings == k + 1:
                new = nn.Embedding(len(CLASSES) + 1, ch.embedding_dim, padding_idx=len(CLASSES))
                with torch.no_grad():
                    new.weight[:-1] = torch.stack([ch.weight[s].mean(0) for s in src])
                setattr(mod, name, new)
    m.config.id2label = dict(enumerate(CLASSES))
    m.config.label2id = {c: i for i, c in enumerate(CLASSES)}
    m.config.num_labels = len(CLASSES)
    if hasattr(m, "loss_function"):
        m.config.anchor_image_size = None
    return m


def predictor(m: nn.Module, size: int = SIZE):
    m.eval()

    @torch.inference_mode()
    def f(im):
        x = torch.from_numpy(cv2.resize(im, (size, size))).permute(2, 0, 1)[None].float() / 255
        o = m(pixel_values=x)
        s, c = o.logits[0].sigmoid().max(1)
        b = o.pred_boxes[0]
        b = torch.cat([b[:, :2] - b[:, 2:] / 2, b[:, :2] + b[:, 2:] / 2], 1).clamp(0, 1)
        k = s > .01
        return b[k].numpy(), s[k].numpy(), c[k].numpy()
    return f


def split() -> tuple[list, list]:
    au = pd.read_csv(OI / "test_attribution.csv").set_index("ImageID").Author.fillna("").to_dict()
    tr, va = [], []
    for it in items("test"):
        (va if zlib.crc32(au[it["id"]].encode()) % 10 == 0 else tr).append(it)
    return tr, va


def augment(im, b, c, r):
    """좌우 반전, 확대 자르기, 밝기·대비, 흐림. 학습 데이터에만 적용한다."""
    if r.random() < .5:
        im, b = im[:, ::-1], np.c_[1 - b[:, 2], b[:, 1], 1 - b[:, 0], b[:, 3]]
    if r.random() < .6:
        s = r.uniform(.55, 1)
        x, y = r.uniform(0, 1 - s, 2)
        n = np.clip((b - [x, y, x, y]) / s, 0, 1)
        keep = np.prod(n[:, 2:] - n[:, :2], 1) * s * s > .35 * np.prod(b[:, 2:] - b[:, :2], 1)
        if keep.any():
            h, w = im.shape[:2]
            im = im[int(y * h):max(int((y + s) * h), int(y * h) + 8), int(x * w):max(int((x + s) * w), int(x * w) + 8)]
            b, c = n[keep], c[keep]
    im = cv2.resize(im, (SIZE, SIZE)).astype(np.float32)
    im = np.clip((im - 127) * r.uniform(.7, 1.3) + 127 + r.uniform(-35, 35), 0, 255)
    if r.random() < .15:
        im = cv2.blur(im, (3, 3))
    return im, b, c


def batch(its, r):
    xs, ls = [], []
    for it in its:
        k = np.array(it["crowd"]) == 0
        b, c = np.array(it["boxes"])[k], np.array(it["cls"])[k]
        im, b, c = augment(image("test", it["id"]), b, c, r)
        xs.append(im.transpose(2, 0, 1) / 255)
        ls.append({"class_labels": torch.tensor(c), "boxes": torch.tensor(
            np.c_[(b[:, 0] + b[:, 2]) / 2, (b[:, 1] + b[:, 3]) / 2, b[:, 2] - b[:, 0], b[:, 3] - b[:, 1]], dtype=torch.float32)})
    return torch.tensor(np.stack(xs), dtype=torch.float32), ls


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=20)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--bs", type=int, default=4)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--probe", type=int, default=0, help="이 횟수만 학습해 속도를 재고 저장하지 않는다")
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    torch.manual_seed(0)
    tr, va = split()
    tr = [t for t in tr if 0 in t["crowd"]]
    m = build()
    for n, p in m.named_parameters():
        p.requires_grad_("backbone" not in n)
    ps = [p for p in m.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(ps, lr=2e-4, weight_decay=1e-4)
    per = len(tr) // a.bs
    total = per * a.epochs
    sch = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1, (s + 1) / 60) * (.05 + .95 * .5 * (1 + math.cos(math.pi * min(1, s / total)))))
    ema = {k: v.clone() for k, v in m.state_dict().items()}
    st, best, hist = 0, -1.0, []
    if CKPT.exists() and not a.probe:
        z = torch.load(CKPT, weights_only=False)
        m.load_state_dict(z["m"]); opt.load_state_dict(z["o"]); sch.load_state_dict(z["s"])
        ema, st, best, hist = z["ema"], z["step"], z["best"], z["hist"]
    print("train", len(tr), "val", len(va), "step", st, "/", total, flush=True)
    t0, run = time.time(), []

    def save(cur):
        tmp = CKPT.with_suffix(".tmp")
        torch.save({"m": cur, "o": opt.state_dict(), "s": sch.state_dict(), "ema": ema, "step": st, "best": best, "hist": hist}, tmp)
        tmp.replace(CKPT)

    while st < total and (time.time() - t0) / 60 < a.minutes:
        ep = st // per
        order = np.random.default_rng(ep).permutation(len(tr))
        i = st % per
        x, y = batch([tr[j] for j in order[i * a.bs:(i + 1) * a.bs]], np.random.default_rng(st))
        m.train()
        for mod in m.modules():
            if isinstance(mod, nn.BatchNorm2d):
                mod.eval()  # 작은 배치에서 통계가 흔들리지 않게 고정
        loss = m(pixel_values=x, labels=y).loss
        if not torch.isfinite(loss):
            raise SystemExit(f"손실이 유한하지 않음: step {st}")
        opt.zero_grad()
        loss.backward()
        nn.utils.clip_grad_norm_(ps, .1)
        opt.step()
        sch.step()
        st += 1
        d = min(.998, st / (st + 50))
        with torch.no_grad():
            for k, v in m.state_dict().items():
                ema[k].mul_(d).add_(v, alpha=1 - d) if v.is_floating_point() else ema[k].copy_(v)
        run.append(loss.item())
        if a.probe and st >= a.probe:
            print("probe", round((time.time() - t0) / st, 2), "s/step", [round(v, 2) for v in run])
            return
        if st % 50 == 0:
            print(f"step {st}/{total} loss {np.mean(run[-50:]):.3f} {(time.time() - t0) / 60:.1f}m", flush=True)
        if st % 100 == 0 and st % per:
            save(m.state_dict())
        if st % per == 0 or st == total:
            cur = {k: v.clone() for k, v in m.state_dict().items()}
            m.load_state_dict(ema)
            r = bench(predictor(m), va, "test")
            hist.append({"step": st, "loss": round(float(np.mean(run[-per:])), 3), "val_map50": r["map50"], "val_map": r["map50_95"]})
            print("val", hist[-1], flush=True)
            if r["map50_95"] > best:
                best = r["map50_95"]
                torch.save(ema, RUNS / "dfine_best.pt")
            m.load_state_dict(cur)
            save(cur)
            (RUNS / "train_log.json").write_text(json.dumps(hist, indent=1))
    if st % per and st < total:
        save(m.state_dict())
    print("finished" if st >= total else "paused", "step", st, "best", best, flush=True)


if __name__ == "__main__":
    main()
