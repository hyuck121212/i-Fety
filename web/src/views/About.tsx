import { useState } from 'react'
import agg from '../../../data/public/daegu_aggregate.json'
import quality from '../../../data/public/data_quality.json'
import risk from '../../../data/public/risk_eval.json'
import visionRaw from '../data/vision.json'

interface Shot { src: string; w: number; h: number; credit: string; url: string; edit: string; license_url: string; dets: { box: number[]; cls: string; score: number }[] }
const vision = visionRaw as unknown as { samples: Shot[] }

const NAME: Record<string, string> = {
  gmm: '가우시안 혼합', iforest: 'Isolation Forest', knn: 'k-최근접', autoencoder: '오토인코더', lof: 'LOF', ecod: 'ECOD',
  robust_z: '로버스트 z', iqr_rule: 'IQR 규칙', ocsvm: 'One-Class SVM', mahalanobis: '마할라노비스',
}
const CLS: Record<string, string> = { car: '승용차', bus: '버스', truck: '트럭', motorcycle: '오토바이', bicycle: '자전거', obstacle: '길가 시설물' }

function Bars({ rows, unit, max }: { rows: { label: string; value: number }[]; unit: string; max?: number }) {
  const m = max ?? Math.max(...rows.map((r) => r.value))
  return (
    <table className="bars"><thead className="sr"><tr><th>항목</th><th>{unit}</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.label} title={`${r.label} ${r.value} (${unit})`}><th scope="row">{r.label}</th>
          <td><i style={{ width: `${(r.value / m) * 100}%` }} /><span>{r.value}</span></td></tr>
      ))}</tbody></table>
  )
}

export function About() {
  const labels = agg.labels as Record<string, string>
  return (
    <main className="doc">
      <a href="#/" className="back">처음으로</a>
      <h1>데이터와 한계</h1>
      <section className="card">
        <h2>이 시연에서 하지 않는 일</h2>
        <p>실제 아이의 위치를 받지 않고, 경찰·소방·학교에 알리지 않으며, 드론을 조종하지 않습니다. 길 비교는 가상 자료로 계산한 참고 정보이고 안전을 보장하지 않습니다.</p>
      </section>
      <section className="card">
        <h2>공공데이터로 확인한 것</h2>
        <p>대구광역시 어린이보호구역 10곳을 2021년에 블랙박스로 관측한 자료입니다. 아래는 관측 한 번에 찍힌 평균 개수이고, 지금 상황이 아닙니다.</p>
        <Bars unit="평균 개수" rows={Object.entries(agg.overall).map(([k, v]) => ({ label: labels[k], value: v })).sort((a, b) => b.value - a.value)} />
        <p>원자료 {quality.mobile.rows_raw.toLocaleString()}행은 고유 관측 {agg.unique_passes.toLocaleString()}건이 날짜와 시각만 바뀌어 반복된 것이었습니다. 그래서 시간대별 결과는 내지 않았고, 등교 시간인 9시 이전 관측은 원래 없습니다.</p>
        <p className="muted">출처: 공공데이터포털, 대구광역시 이동체·고정체 위험요소 (15097371, 15097372)</p>
      </section>
      <section className="card">
        <h2>특이 구간을 찾는 모델</h2>
        <p>일부러 섞은 이상 조합을 얼마나 잘 골라내는지 비교했습니다. 학습에 쓰지 않은 학교 3곳에서 잰 평균 정밀도이며, 무작위로 고르면 0.1입니다. 사고를 예측한 정확도가 아닙니다.</p>
        <Bars unit="평균 정밀도" max={1} rows={risk.models.map((m) => ({ label: NAME[m.model] ?? m.model, value: Math.round(m.holdout_ap * 100) / 100 })).sort((a, b) => b.value - a.value)} />
      </section>
      <Vision />
      <p className="muted">지도 연구에는 © OpenStreetMap 기여자의 자료(ODbL)를 썼고, 이 화면의 마을은 직접 만든 가상 지도입니다.</p>
    </main>
  )
}

function Vision() {
  const [i, setI] = useState(0)
  const s = vision.samples[i]
  if (!s) return null
  return (
    <section className="card">
      <h2>사진 속 탈것과 시설물 찾기</h2>
      <p>직접 학습한 모델이 공개 사진에서 미리 찾아 둔 결과입니다. 앱에서 새 사진을 분석하지는 않습니다. 쓰레기통을 승용차로 보는 것처럼 틀릴 때가 있고, 길이 위험한지는 판단하지 않습니다.</p>
      <div className="row wrap" role="group" aria-label="사진 선택">{vision.samples.map((x, j) => <button key={x.src} aria-pressed={i === j} onClick={() => setI(j)}>사진 {j + 1}</button>)}</div>
      <figure className="shot">
        <svg viewBox={`0 0 ${s.w} ${s.h}`} role="img" aria-label={`검출 결과 ${s.dets.length}개`}>
          <image href={`./vision/${s.src}`} width={s.w} height={s.h} />
          {s.dets.map((d, k) => {
            const [x, y, X, Y] = d.box
            const ty = Math.max(y, 20)
            return <g key={k}><rect x={x} y={y} width={X - x} height={Y - y} className="box" /><rect x={x} y={ty - 20} width={18} height={20} className="cap" /><text x={x + 9} y={ty - 5} textAnchor="middle">{k + 1}</text></g>
          })}
        </svg>
        <ol className="found">{s.dets.map((d, k) => <li key={k}>{CLS[d.cls]} {Math.round(d.score * 100)}%</li>)}</ol>
        <figcaption>{s.credit}, <a href={s.license_url}>CC BY 2.0</a>, <a href={s.url} rel="noreferrer">원본</a> ({s.edit})</figcaption>
      </figure>
    </section>
  )
}
