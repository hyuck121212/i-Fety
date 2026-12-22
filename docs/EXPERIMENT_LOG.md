# 실험 기록

기계가 읽을 수 있는 결과는 `data/public/*.json`에 있습니다. 실행 환경은 Windows 11, Ryzen 7 7735HS, GPU 없음, Python 3.11입니다. 다른 작업이 함께 돌던 PC라서 **지연 시간은 상대 비교로만** 보세요.

## 1. 원자료 점검에서 바뀐 계획

| 단계 | 확인한 것 | 조치 |
|---|---|---|
| 내려받기 | 이동체 시간별 자료 86,914행, 고정체 시간별 자료 86,914행 | 해시와 수정일을 `source_registry.json`에 기록 |
| 완전 중복 | 이동체 자료에서 6,907행 | 제거 후 80,005행 |
| 관측 시각 | 모두 09시 이후. 등교 시간대(09시 이전) 관측 0건 | 등교 시간 분석을 하지 않음 |
| 복제 | 같은 구간·방향·분초·이동체 수가 여러 날짜와 4시간·8시간 간격으로 반복. 고유 관측 4,750건(중앙값 20회 복제) | 복제를 접고 시간 특징을 모두 제거 |

이동체 값은 복제마다 같은데 고정체 값은 조금씩 다릅니다. 제공 기관의 설명에서 이유를 찾지 못했으므로, 고정체 값은 복제끼리 평균해 도시 전체 평균에만 썼습니다.

## 2. 이상탐지

### 폐기한 1차 실험
구간·날짜·시간 단위로 묶고 앞 70% 날짜로 학습, 뒤 30%로 평가했습니다. kNN의 평균 정밀도(AP)가 0.99로 나왔지만 교차검증은 0.34였습니다. 확인해 보니 평가 관측의 98%가 학습 구간에 똑같은 값으로 들어 있었습니다. 위의 복제 때문이며, 결과를 모두 버렸습니다.

### 최종 실험
- 단위: 고유 관측. 입력: 이동체 10종의 개수(log1p, 표준화)
- 분할: 학교 7곳으로 개발(학교 단위 7겹 교차검증), 학교 3곳은 통째로 떼어 최종 평가
- 합성 교란: 평가 관측 10%에 적재물 급증, 이륜차 혼재, 차량·보행 밀집, 조합 깨짐을 넣고 구분하는지 측정. 무작위 AP는 0.1
- 선정 기준: 개발 학교의 교차검증 AP(평가 전에 정함)

| 모델 | 교차검증 AP | 최종 AP | 최종 ROC-AUC | 오경보율(목표 5%) | 순위 안정성 | 사고다발지 상관 [95% 구간] |
|---|---|---|---|---|---|---|
| GMM (12개 성분) | 0.410 | 0.371 | 0.757 | 17.0% | 0.73 | 0.10 [-0.25, 0.42] |
| ECOD | 0.375 | 0.313 | 0.764 | 9.8% | 0.82 | 0.14 [-0.19, 0.42] |
| kNN | 0.349 | 0.286 | 0.750 | 31.8% | 0.76 | 0.13 [-0.36, 0.54] |
| 오토인코더 | 0.343 | 0.387 | 0.802 | 7.9% | 0.60 | 0.16 [-0.06, 0.34] |
| Isolation Forest (기존 방식) | 0.323 | 0.281 | 0.743 | 11.3% | 0.80 | 0.13 [-0.20, 0.42] |
| LOF | 0.315 | 0.301 | 0.772 | 11.9% | 0.48 | 0.09 [-0.19, 0.34] |
| 로버스트 z | 0.295 | 0.243 | 0.742 | 7.1% | 0.83 | 0.21 [-0.13, 0.49] |
| IQR 규칙 | 0.281 | 0.233 | 0.727 | 7.6% | 0.72 | 0.23 [-0.04, 0.44] |
| One-Class SVM | 0.259 | 0.238 | 0.717 | 15.2% | 0.71 | 0.00 [-0.21, 0.21] |
| 마할라노비스 | 0.246 | 0.203 | 0.716 | 11.9% | 0.71 | 0.07 [-0.26, 0.40] |

읽는 법
- 정답 라벨이 없습니다. AP는 **우리가 정의한 교란**을 찾는 능력이지 사고 예측 정확도가 아닙니다.
- 최종 평가에서는 오토인코더가 GMM보다 조금 높았습니다. 평가 결과를 보고 모델을 바꾸면 평가의 의미가 없어지므로 GMM을 유지했습니다.
- GMM은 처음 보는 학교에서 오경보가 17%로 목표 5%를 크게 넘습니다. 새 지역에 쓰려면 그 지역 자료로 임계값을 다시 잡아야 합니다.
- 사고다발지(2017~2024년 보행어린이·스쿨존어린이·자전거, 300m 이내)와의 순위 상관은 10개 모델 모두 95% 구간이 0을 포함합니다. **이상 점수가 실제 사고와 관련 있다는 근거를 얻지 못했습니다.**
- 실패: MinCovDet은 0이 많은 자료에서 수치 경고가 반복되어 Ledoit-Wolf 마할라노비스로 바꿨습니다.

## 3. 경로

실제 보행망(OSM, 로컬 연구)과 가상 마을에서 같은 비용 함수를 썼습니다. 가중치는 특이 구간 지표 2.0, 자료 없음 0.6, 횡단 25m, 우회 한도 35%입니다. 실제 정답 경로가 없어 이 값은 **검증된 최적값이 아니라 설계값**입니다.

| 항목 | 실제 보행망 | 가상 마을 |
|---|---|---|
| 지점 / 도로 | 6,375 / 8,643 | 49 / 69 |
| 비교한 출발·도착 쌍 | 288 (경로 없음 11) | 1,128 |
| 참고 경로가 최단 경로와 다른 비율 | 9% | 31% |
| 평균 우회 | 0.08% | 0.6% (최대 20.5%) |
| 특이 구간 지표 감소 | 17.2% | 6.7% |
| 탐색 지점 수 Dijkstra → A* | 234 → 109 | 측정 안 함 |

- 실제 도로 중 관측이 붙는 구간은 2.8%이고, 추천 경로의 평균 97.7%가 자료 없는 길이었습니다. 이 자료로는 실제 동네의 안전 경로를 말할 수 없습니다. 지표 감소 17.2%는 짧은 길에 관측 구간이 걸린 일부 쌍만의 평균입니다.
- 보행망의 최대 연결 덩어리 비율이 38%인 것은 서로 떨어진 10개 구역을 함께 잘랐기 때문입니다.
- A*는 Dijkstra와 같은 비용의 경로를 찾으면서 살펴보는 지점이 절반 이하입니다. NetworkX와 비용이 일치하는지 테스트합니다.

## 4. 가상 순찰

무작위 60개 사례(지점 8~15곳, 15분)에서 단순 탐욕법과 OR-Tools를 비교했습니다. 우선도 합은 평균 3.82 대 4.24로 OR-Tools가 12.4% 높았습니다. 50건은 OR-Tools, 7건은 탐욕법이 나았습니다. 0.2초로 계산을 제한해서 OR-Tools가 항상 이기지는 않습니다.

VISION_SECTION

## 재현 순서

앱을 실행하는 데는 필요 없습니다. 내려받는 자료는 약 1GB이고 GPU 없이 돕니다. 난수 시드는 고정했지만 이상탐지 외의 결과는 라이브러리 버전에 따라 조금 달라질 수 있습니다.

```bash
.venv/Scripts/python -m pip install --extra-index-url https://download.pytorch.org/whl/cpu -r ml/requirements.txt
export PYTHONPATH=ml PYTHONUTF8=1      # PowerShell: $env:PYTHONPATH='ml'; $env:PYTHONUTF8='1'
```

아래의 `python`은 위 가상환경의 Python입니다.

**공공데이터와 이상탐지**

```bash
python -m ifety_ml.collect             # data/raw 에 내려받고 해시 기록
python -m ifety_ml.preprocess          # 검사, 중복·복제 제거, 연구용 DB
python -m ifety_ml.risk_run --all      # 10개 모델 비교와 선정
```

**경로와 가상 마을**

[South Korea 추출본](https://download.geofabrik.de/asia/south-korea-latest.osm.pbf)을 `data/raw/osm/south-korea.osm.pbf`로 저장한 뒤 실행합니다. 추출본은 날마다 갱신되어 지점 수가 달라집니다.

```bash
python -m ifety_ml.osm_extract && python -m ifety_ml.osm_routes
python -m ifety_ml.town && python -m ifety_ml.parity    # 가상 마을, 공개용 모델, Python·TypeScript 대조 표본
```

**객체 검출**

`https://storage.googleapis.com/openimages/` 아래의 다섯 파일을 `data/raw/openimages/`에, [YOLOX-Nano ONNX](https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.onnx)를 `ml/runs/weights/`에 저장합니다.

- `v7/oidv7-class-descriptions-boxable.csv`
- `v5/test-annotations-bbox.csv`, `v5/validation-annotations-bbox.csv`
- `2018_04/test/test-images-with-rotation.csv`, `2018_04/validation/validation-images-with-rotation.csv`

```bash
python -m ifety_ml.vision_data                                  # 사람이 없는 사진만 골라 줄여 저장
python -m ifety_ml.vision_base --model yolox_nano               # ssdlite, dfine_n 도 같은 방법
python -m ifety_ml.vision_train --minutes 150                   # 멈추면 다시 실행해 이어서 학습
python -m ifety_ml.vision_onnx export --weights best --size 448
python -m ifety_ml.vision_onnx predict --name dfine_best_448 --seconds 600
python -m ifety_ml.vision_onnx score --name dfine_best_448      # --degrade blur|backlight|occlusion
python -m ifety_ml.vision_report latency
python -m ifety_ml.vision_report write
```
