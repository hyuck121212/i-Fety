"""원자료 정합성 검사, 중복 제거, 연구용 SQLite 구축, 공개 가능한 도시 단위 집계 생성.

- 연구 DB(data/private/research.sqlite)는 실제 구간 정보를 포함하므로 깃과 서버에서 제외한다.
- 공개 집계(data/public/daegu_aggregate.json)는 도시 전체 평균만 담고 학교·구간·좌표·날짜를 담지 않는다.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW, PRIV, PUB = (ROOT / "data" / d for d in ("raw", "private", "public"))
KEY = ["school", "segment", "ts", "camera"]
MOBILE = {"승용 또는 승합자동차": "car", "사람": "person", "자전거": "bicycle", "버스": "bus", "트럭": "truck",
          "개인형 이동수단": "pm", "오토바이": "motorcycle", "건설용 중장비": "heavy",
          "도로 위 주차금지 적재물": "obstacle", "이동식 홍보 전시물 또는 안내판": "signboard"}
FIXED = {"기둥": "pillar", "울타리": "fence", "보호 기둥": "bollard", "교통 표지판": "sign",
         "전력 또는 신호등 제어함": "cabinet", "횡단보도": "crosswalk", "소화전": "hydrant",
         "버스 또는 택시 정류장": "stop", "신호등": "signal", "벤치": "bench"}
BASE = {"어린이보호구역명": "school", "구간분류명": "segment", "카메라 방향": "camera",
        "구간시작위도": "lat0", "구간시작경도": "lon0", "구간종료위도": "lat1", "구간종료경도": "lon1"}
MIN_GROUP = 1000  # 공개 집계의 최소 관측 수


def load(name: str, cols: dict[str, str], total: str) -> tuple[pd.DataFrame, dict]:
    d = pd.read_csv(RAW / f"{name}.csv", encoding="cp949")
    d.columns = d.columns.str.strip()
    missing = (set(cols) | set(BASE) | {total, "날짜", "시간"}) - set(d.columns)
    if missing:
        raise ValueError(f"{name}: 스키마 변경 감지, 없는 열 {missing}")
    q = {"rows_raw": len(d), "exact_duplicates": int(d.duplicated().sum()), "missing_values": int(d.isna().sum().sum())}
    d = d.drop_duplicates()
    q["total_mismatch"] = int((d[list(cols)].sum(axis=1) != d[total]).sum())
    q["negative"] = int((d[list(cols)] < 0).sum().sum())
    d["ts"] = pd.to_datetime(d["날짜"].str.strip() + " " + d["시간"].str.strip())
    d = d.rename(columns={**BASE, **cols})[list(BASE.values()) + ["ts"] + list(cols.values())]
    q["out_of_daegu"] = int((~d.lat0.between(35.6, 36.1) | ~d.lon0.between(128.3, 128.8)).sum())
    q["same_key_rows"] = int(d.duplicated(KEY).sum())
    agg = {c: "first" for c in ("lat0", "lon0", "lat1", "lon1")} | {c: "mean" for c in cols.values()}
    d = d.groupby(KEY, as_index=False).agg(agg)
    q["rows_clean"], q["period"] = len(d), [str(d.ts.min()), str(d.ts.max())]
    return d, q


def unique_passes(obs: pd.DataFrame) -> pd.DataFrame:
    """원자료는 같은 관측(구간·방향·분초·이동체 수)이 여러 날짜와 4시간 간격으로 복제돼 있다.

    복제를 접어 고유 관측만 남기고, 복제마다 조금씩 다른 고정체 값은 평균한다. 복제된 날짜·시각은
    실제 관측 시점으로 볼 수 없으므로 시간 특징은 만들지 않는다.
    """
    mob, fix = list(MOBILE.values()), list(FIXED.values())
    k = ["school", "segment", "camera", "mmss", *mob]
    g = obs.assign(mmss=obs.ts.dt.strftime("%M:%S")).groupby(k)
    return g[fix + ["lat0", "lon0", "lat1", "lon1"]].mean().join(g.size().rename("copies")).reset_index()


def main() -> None:
    m, qm = load("daegu_mobile_hourly", MOBILE, "위험요소 개수(이동체)")
    f, qf = load("daegu_fixed_hourly", FIXED, "위험요소 개수(고정체)")
    obs = m.merge(f[KEY + list(FIXED.values())], on=KEY, how="left", validate="1:1")
    u = unique_passes(obs)
    day = obs.ts.dt.strftime('%Y-%m-%d')
    quality = {"mobile": qm, "fixed": qf, "joined": len(obs), "fixed_unmatched": int(obs.pillar.isna().sum()),
               "schools": int(obs.school.nunique()), "segments": int(obs.groupby(["school", "segment"]).ngroups),
               "unique_passes": len(u), "copies_median": float(u.copies.median()),
               "replicated_share": round(1 - len(u) / len(obs), 4), "dates": int(day.nunique()), "obs_by_hour": {int(k): int(v) for k, v in obs.ts.dt.hour.value_counts().sort_index().items()}}
    PRIV.mkdir(parents=True, exist_ok=True)
    PUB.mkdir(parents=True, exist_ok=True)
    db = PRIV / "research.sqlite"
    with sqlite3.connect(db) as con:
        manifest = json.loads((RAW / "manifest.json").read_text("utf-8"))
        pd.DataFrame(manifest.values()).to_sql("source_registry", con, if_exists="replace", index=False)
        obs.assign(ts=obs.ts.astype(str)).to_sql("observations", con, if_exists="replace", index=False)
        u.to_sql("passes", con, if_exists="replace", index=False)
        con.execute("CREATE INDEX IF NOT EXISTS ix_pass ON passes(school, segment)")
    pub = {"scope": "대구광역시 어린이보호구역 10개소 전체 평균", "period": "2021-07 ~ 2021-11", "realtime": False,
           "unit": "블랙박스 관측 1회당 평균 검출 수", "unique_passes": len(u), "min_group": MIN_GROUP,
           "time_of_day": None, "time_note": "원자료에서 같은 관측이 날짜·시각만 바뀌어 반복되므로 시간대별 값은 공개하지 않음",
           "labels": {v: k for k, v in MOBILE.items()},
           "overall": {k: round(float(v), 2) for k, v in u[list(MOBILE.values())].mean().items()},
           "fixed_labels": {v: k for k, v in FIXED.items()},
           "fixed_overall": {k: round(float(v), 2) for k, v in u[list(FIXED.values())].mean().items()},
           "source": "공공데이터포털 15097371, 15097372 (대구광역시)"}
    if len(u) < MIN_GROUP:
        raise SystemExit("관측 수가 공개 기준보다 적어 집계를 내보내지 않음")
    (PUB / "daegu_aggregate.json").write_text(json.dumps(pub, ensure_ascii=False, indent=1), "utf-8")
    (PUB / "data_quality.json").write_text(json.dumps(quality, ensure_ascii=False, indent=1), "utf-8")
    src = json.loads((ROOT / "data/sources.json").read_text("utf-8"))
    keep = ("url", "license", "registered", "modified", "update_cycle", "fetched_at", "bytes", "sha256", "stale")
    reg = {k: {**v, **{f: manifest.get(k, {}).get(f) for f in keep}} for k, v in src.items()}
    (PUB / "source_registry.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(quality, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
