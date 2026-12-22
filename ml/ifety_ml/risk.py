"""비지도 이상탐지 모델 비교.

정답 라벨이 없으므로 '사고 예측 정확도'를 재지 않는다. 대신 다음을 잰다.
1) 합성 교란 탐지: 평가 구간 일부에 정해진 교란을 넣고 원래 관측과 구분하는지(ROC-AUC, AP)
2) 오경보 이동: 학습 95% 분위 임계값이 미래 기간에서도 5% 근처인지
3) 순위 안정성: 전반/후반 기간의 구간 평균 점수 순위 상관
4) 외부 참고: 공식 사고다발지와의 순위 상관(학교 단위 부트스트랩 CI)

모델·설정 선택은 개발 기간의 학교 단위 교차검증만 사용하고, 마지막 기간은 최종 보고에만 쓴다.
"""
from __future__ import annotations

import os
import warnings

os.environ.setdefault("OMP_NUM_THREADS", "2")

import numpy as np
from sklearn.covariance import LedoitWolf
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.mixture import GaussianMixture
from sklearn.neighbors import LocalOutlierFactor, NearestNeighbors
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import RobustScaler, StandardScaler
from sklearn.svm import OneClassSVM

F = ["car", "person", "bicycle", "bus", "truck", "pm", "motorcycle", "heavy", "obstacle", "signboard"]
SEED = 42
SCEN = ("obstruction", "two_wheel", "crowding", "broken_mix")


class Det:
    """log1p + 표준화 뒤 점수(클수록 특이)를 내는 공통 껍데기."""

    def __init__(self, kind: str, seed: int = SEED, **kw):
        self.kind, self.seed, self.kw = kind, seed, kw

    def fit(self, X: np.ndarray) -> "Det":
        k, kw = self.kind, self.kw
        L = np.log1p(X)
        self.sc = (RobustScaler(unit_variance=True) if k in ("robust_z", "iqr_rule") else StandardScaler()).fit(L)
        Z = self.sc.transform(L)
        if k in ("ecod",):
            self.ref = np.sort(Z, axis=0)
        elif k == "iforest":
            self.m = IsolationForest(random_state=self.seed, n_jobs=1, **kw).fit(Z)
        elif k == "lof":
            self.m = LocalOutlierFactor(novelty=True, **kw).fit(Z)
        elif k == "knn":
            self.m = NearestNeighbors(**kw).fit(Z)
        elif k == "mahalanobis":  # MCD는 희소 계수 자료에서 행렬식이 붕괴해 Ledoit-Wolf 수축으로 대체
            self.m = LedoitWolf().fit(Z)
        elif k == "ocsvm":
            r = np.random.default_rng(self.seed)
            self.m = OneClassSVM(**kw).fit(Z[r.choice(len(Z), min(3000, len(Z)), replace=False)])
        elif k == "gmm":
            self.m = GaussianMixture(random_state=self.seed, reg_covar=1e-2, **kw).fit(Z)
        elif k == "autoencoder":
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self.m = MLPRegressor(random_state=self.seed, max_iter=40, early_stopping=True, **kw).fit(Z, Z)
        return self

    def score(self, X: np.ndarray) -> np.ndarray:
        k = self.kind
        Z = self.sc.transform(np.log1p(X))
        if k == "robust_z":
            return np.clip(Z, 0, 8).mean(1)
        if k == "iqr_rule":  # 규칙 기반: 1.5*IQR 상한을 넘은 항목 수 + 총량으로 동점 해소
            return (Z > 2.7).sum(1) + 1e-3 * Z.sum(1)
        if k == "ecod":
            n = len(self.ref)
            s = np.zeros((len(Z), 2))
            for j in range(Z.shape[1]):
                hi = (n - np.searchsorted(self.ref[:, j], Z[:, j], "left") + 1) / (n + 1)
                lo = (np.searchsorted(self.ref[:, j], Z[:, j], "right") + 1) / (n + 1)
                s += np.c_[-np.log(np.minimum(hi, 1)), -np.log(np.minimum(lo, 1))]
            return s.max(1)
        if k == "knn":
            return self.m.kneighbors(Z)[0].mean(1)
        if k == "mahalanobis":
            return self.m.mahalanobis(Z)
        if k == "gmm":
            return -self.m.score_samples(Z)
        if k == "autoencoder":
            return ((self.m.predict(Z) - Z) ** 2).mean(1)
        return -self.m.score_samples(Z)


GRID: dict[str, list[dict]] = {
    "robust_z": [{}], "iqr_rule": [{}], "ecod": [{}],
    "iforest": [{"n_estimators": 100}, {"n_estimators": 300, "max_samples": 1024},
                {"n_estimators": 300, "max_samples": 1024, "max_features": 0.6}],
    "lof": [{"n_neighbors": 20}, {"n_neighbors": 100}],
    "knn": [{"n_neighbors": 5}, {"n_neighbors": 30}],
    "mahalanobis": [{}], "ocsvm": [{"nu": 0.05, "gamma": "scale"}, {"nu": 0.2, "gamma": 0.03}],
    "gmm": [{"n_components": 4}, {"n_components": 12}],
    "autoencoder": [{"hidden_layer_sizes": (32, 4, 32)}, {"hidden_layer_sizes": (32, 7, 32)}],
}


def perturb(X: np.ndarray, ref: np.ndarray, scen: str, rng: np.random.Generator) -> np.ndarray:
    P, q95 = X.copy(), np.quantile(ref, .95, axis=0)
    ix = {f: i for i, f in enumerate(F)}
    add = {"obstruction": ("obstacle", "signboard", "heavy"), "two_wheel": ("motorcycle", "bicycle", "pm"),
           "crowding": ("car", "person", "truck")}
    if scen == "broken_mix":  # 항목별 분포는 그대로 두고 동시 발생 관계만 깨뜨린다
        return np.column_stack([rng.permutation(ref[:, j])[:len(X)] for j in range(X.shape[1])])
    for f in add[scen]:
        P[:, ix[f]] += np.maximum(q95[ix[f]], .5) * rng.uniform(.5, 1.0, len(X))
    return P


def evaluate(det: Det, te: np.ndarray, ref: np.ndarray, seed: int) -> dict:
    rng = np.random.default_rng(seed)
    pick = rng.random(len(te)) < .1
    out = {}
    base = det.score(te[~pick])
    for s in SCEN:
        a = det.score(perturb(te[pick], ref, s, rng))
        y = np.r_[np.zeros(len(base)), np.ones(len(a))]
        v = np.r_[base, a]
        out[s] = (roc_auc_score(y, v), average_precision_score(y, v))
    return out
