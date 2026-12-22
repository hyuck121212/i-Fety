"""이상탐지 비교 실행기. 모델마다 독립 프로세스로 돌리고 마지막에 합친다.

python -m ifety_ml.risk_run --model iforest   (모델 하나)
python -m ifety_ml.risk_run --merge           (표·선정·가중치 저장)
python -m ifety_ml.risk_run --all             (전부 병렬 실행 후 합치기)
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .risk import GRID, SCEN, SEED, Det, F, evaluate  # 스레드 수 설정 때문에 numpy 보다 먼저

import joblib
import numpy as np
import pandas as pd
from scipy.stats import rankdata, spearmanr
from sklearn.model_selection import GroupKFold

ROOT = Path(__file__).resolve().parents[2]
PRIV, PUB, ART = ROOT / "data/private", ROOT / "data/public", ROOT / "artifacts/private"
RUNS = ROOT / "ml/runs/risk"


def load():
    """고유 관측과 개발용 여부. 최종 평가용 학교 3곳은 통째로 떼어 둔다."""
    with sqlite3.connect(PRIV / "research.sqlite") as con:
        w = pd.read_sql("SELECT * FROM passes", con)
    w = w.sort_values(["school", "segment", "camera", "mmss"]).reset_index(drop=True)
    held = np.random.default_rng(SEED).permutation(sorted(w.school.unique()))[:3]
    return w, ~w.school.isin(held)


def accidents() -> pd.DataFrame:
    with sqlite3.connect(PRIV / "research.sqlite") as con:
        seg = pd.read_sql("SELECT school,segment,avg(lat0+lat1)/2 lat,avg(lon0+lon1)/2 lon "
                          "FROM passes GROUP BY 1,2", con)
    hs = pd.read_csv(ROOT / "data/raw/accident_hotspots.csv", low_memory=False,
                     usecols=["사고유형구분", "사고연도", "위도", "경도", "사고건수"])
    hs = hs[hs["사고유형구분"].isin(["보행어린이", "스쿨존어린이", "자전거"]) & (hs["사고연도"] >= 2017)]
    dy = (seg.lat.to_numpy()[:, None] - hs["위도"].to_numpy()) * 111_000
    dx = (seg.lon.to_numpy()[:, None] - hs["경도"].to_numpy()) * 111_000 * np.cos(np.radians(35.85))
    seg["acc"] = ((np.hypot(dx, dy) < 300) * hs["사고건수"].to_numpy()).sum(1)
    return seg


def run(k: str) -> None:
    t0 = time.time()
    w, isdev = load()
    dev, hold = w[isdev], w[~isdev]
    X, H = dev[F].to_numpy(float), hold[F].to_numpy(float)
    Xs, gs = X, dev.school.to_numpy()
    cvs = []
    for kw in GRID[k]:
        r = []
        for i, (a, b) in enumerate(GroupKFold(7).split(Xs, groups=gs)):
            e = evaluate(Det(k, **kw).fit(Xs[a]), Xs[b], Xs[a], i)
            r.append([e[s][1] for s in SCEN])
        cvs.append((kw, np.array(r)))
    kw, r = max(cvs, key=lambda c: c[1].mean())
    t = time.perf_counter()
    d = Det(k, **kw).fit(X)
    fit_s = time.perf_counter() - t
    t = time.perf_counter()
    sh = d.score(H)
    us = (time.perf_counter() - t) / len(H) * 1e6
    sd = d.score(X)
    es = [evaluate(d, H, X, 100 + i) for i in range(10)]
    # 순위 안정성: 떼어 둔 학교에서 구간별 관측을 무작위로 반씩 나눠 구간 평균 순위를 비교
    rs = []
    for i in range(20):
        half = np.random.default_rng(i).random(len(hold)) < .5
        m = hold.assign(s=sh, half=half).groupby(["school", "segment", "half"]).s.mean().unstack().dropna()
        rs.append(spearmanr(m[True], m[False])[0])
    s_all = pd.concat([dev.assign(s=sd), hold.assign(s=sh)]).groupby(["school", "segment"]).s.mean()
    al = s_all.rename("s").reset_index().merge(accidents(), on=["school", "segment"])
    g = [(x.s.to_numpy(), x.acc.to_numpy()) for _, x in al.groupby("school")]
    rng, boots = np.random.default_rng(0), []
    for _ in range(1000):
        ii = rng.integers(0, len(g), len(g))
        u, v = np.concatenate([g[i][0] for i in ii]), np.concatenate([g[i][1] for i in ii])
        if np.ptp(v) > 0:
            boots.append(np.corrcoef(rankdata(u), rankdata(v))[0, 1])
    row = {
        "model": k, "params": {p: list(v) if isinstance(v, tuple) else v for p, v in kw.items()},
        "configs_tried": len(cvs), "cv_ap": round(float(r.mean()), 4),
        "cv_ap_sd_over_school_folds": round(float(r.mean(1).std()), 4),
        "holdout_ap": round(float(np.mean([[e[s][1] for s in SCEN] for e in es])), 4),
        "holdout_auc": round(float(np.mean([[e[s][0] for s in SCEN] for e in es])), 4),
        "holdout_ap_by_scenario": {s: round(float(np.mean([e[s][1] for e in es])), 4) for s in SCEN},
        "false_alarm_at_train_q95": round(float((sh > np.quantile(sd, .95)).mean()), 4),
        "rank_stability": round(float(np.mean(rs)), 4),
        "hotspot_spearman": round(float(spearmanr(al.s, al.acc)[0]), 3),
        "hotspot_ci95": [round(float(np.quantile(boots, q)), 3) for q in (.025, .975)],
        "fit_s": round(fit_s, 3), "score_us_per_row": round(us, 2),
        "dev_passes": len(dev), "holdout_passes": len(hold),
    }
    RUNS.mkdir(parents=True, exist_ok=True)
    joblib.dump({"det": d, "q95": float(np.quantile(sd, .95)), "features": F}, RUNS / f"{k}.joblib")
    (RUNS / f"{k}.json").write_text(json.dumps(row, ensure_ascii=False), "utf-8")
    print(f"{k} {time.time() - t0:.0f}s cv_ap={row['cv_ap']}", flush=True)


def merge() -> None:
    rows = sorted((json.loads(p.read_text("utf-8")) for p in RUNS.glob("*.json")), key=lambda r: -r["cv_ap"])
    rows = [r for r in rows if "dev_passes" in r]  # 폐기한 날짜 분할 실험의 결과 파일은 쓰지 않는다
    if missing := set(GRID) - {r["model"] for r in rows}:
        raise SystemExit(f"실행되지 않은 모델: {missing}")
    ART.mkdir(parents=True, exist_ok=True)
    for name in {rows[0]["model"], "iforest"}:
        (ART / f"risk_{name}.joblib").write_bytes((RUNS / f"{name}.joblib").read_bytes())
    rep = {
        "unit": "복제를 제거한 고유 관측", "split": "학교 7곳=개발(학교 단위 7겹 교차검증), 학교 3곳=최종 평가",
        "contamination_in_eval": 0.1, "seed": SEED, "selected_by": "cv_ap (개발 학교 7곳, 학교 단위 교차검증)",
        "selected": rows[0]["model"], "models": rows,
        "discarded": "날짜 기준 분할은 평가 관측의 98%가 학습에 복제돼 있어 폐기(kNN AP 0.99로 과대평가됨)",
        "failed": {"MinCovDet": "0이 많은 계수 자료에서 행렬식이 붕괴해 수치 경고가 반복되고 안정적으로 수렴하지 않음. Ledoit-Wolf로 대체"},
        "note": "합성 교란 탐지 성능이며 실제 사고 예측 정확도가 아니다.",
    }
    (PUB / "risk_eval.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), "utf-8")
    drop = ["holdout_ap_by_scenario", "params", "dev_passes", "holdout_passes"]
    print(pd.DataFrame(rows).drop(columns=drop).to_string(index=False))
    for r in rows:
        print(r["model"], r["params"], r["holdout_ap_by_scenario"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", choices=list(GRID))
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    if a.model:
        run(a.model)
    if a.all:
        def one(k):
            return subprocess.run([sys.executable, "-m", "ifety_ml.risk_run", "--model", k]).returncode
        with ThreadPoolExecutor(2) as ex:
            codes = list(ex.map(one, GRID))
        if any(codes):
            raise SystemExit("일부 모델 실행 실패")
    if a.merge or a.all:
        merge()


if __name__ == "__main__":
    main()
