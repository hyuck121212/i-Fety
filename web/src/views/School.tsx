import { useEffect, useMemo, useState } from 'react'
import { clock, NOTE } from '../labels'
import { ErrorNote, LinkState, SosCard, TownMap } from '../parts'
import { edgeById, edgeName, level, LEVEL_LABEL, mid, town } from '../town'
import type { Backend, PatrolNote, SchoolState, Score, Why } from '../types'
import { useAction, useLive } from '../useLive'
import { SosActions } from './Parent'

export function SchoolView({ api, leave }: { api: Backend; leave: () => void }) {
  const { data: s, link, syncedAt, refresh } = useLive<SchoolState>(api)
  const act = useAction(refresh)
  if (!s) return <main className="phone"><p className="muted">{link === 'offline' ? '서버에 연결하지 못했습니다. 다시 연결하고 있습니다.' : '불러오는 중'}</p></main>
  const live = s.sos.filter((x) => x.status === 'open' || x.status === 'acknowledged')
  const past = s.sos.filter((x) => !live.includes(x))
  return (
    <main className="desk">
      <header className="top">
        <a href="#/" className="back">처음으로</a><h1>{s.name}</h1>
        <LinkState link={link} syncedAt={syncedAt} live={api.live} />
        <button className="ghost" onClick={leave}>나가기</button>
      </header>
      {link === 'offline' && <div className="error" role="alert">지금 화면은 최신이 아닐 수 있습니다. 새 요청이 보이지 않을 수 있습니다.</div>}
      <ErrorNote text={act.error} />
      <div className="cols">
        <div>
          <h2>도움 요청 {live.length > 0 && <span className="count">{live.length}</span>}</h2>
          {live.map((x) => <SosCard key={x.id} sos={x}><SosActions sos={x} role="school" act={act} api={api} /></SosCard>)}
          {!live.length && <section className="card"><p className="muted">처리할 요청이 없습니다.</p></section>}
          {past.length > 0 && <details className="card"><summary>지난 요청 {past.length}건</summary>{past.map((x) => <SosCard key={x.id} sos={x} />)}</details>}
          <Patrol api={api} s={s} act={act} />
        </div>
        <Analysis api={api} />
      </div>
    </main>
  )
}

function Reasons({ why }: { why: Why[] }) {
  if (!why.length) return <p className="muted">눈에 띄게 다른 항목이 없습니다.</p>
  return (
    <table className="data"><thead><tr><th>항목</th><th>관측</th><th>평소</th></tr></thead>
      <tbody>{why.map((w) => <tr key={w.feature}><td>{town.features[w.feature]}</td><td>{w.value}</td><td>{w.typical}</td></tr>)}</tbody></table>
  )
}

function Analysis({ api }: { api: Backend }) {
  const [pick, setPick] = useState<string | null>(null)
  const e = pick ? edgeById.get(pick)! : null
  return (
    <div>
      <h2>가상 마을 길 분석</h2>
      <section className="card">
        <TownMap label="가상 마을 구간별 특이 정도" onPick={setPick} picked={pick} />
        {e ? (
          <div aria-live="polite">
            <div className="row between"><h3>{edgeName(e.id)}</h3><span className={`tag lv-${level(e.risk)}`}>{LEVEL_LABEL[level(e.risk)]}</span></div>
            {e.risk === null
              ? <p>관측이 없어 판단하지 않습니다. 위험이 낮다는 뜻이 아닙니다.</p>
              : <><p>가상 관측 {e.passes}회{e.passes < 20 && ', 관측이 적어 참고만 하세요'}</p><Reasons why={e.why ?? []} /></>}
          </div>
        ) : <p className="muted">길을 고르면 평소와 다른 항목을 보여 줍니다. 특이 정도는 사고 확률이 아닙니다.</p>}
      </section>
      {api.live && <TryScore api={api} />}
    </div>
  )
}

const KNOBS = ['car', 'motorcycle', 'bicycle', 'obstacle', 'signboard'] as const

function TryScore({ api }: { api: Backend }) {
  const [v, setV] = useState<Record<string, number>>(() => Object.fromEntries(KNOBS.map((k) => [k, town.typical[k]])))
  const [r, setR] = useState<Score | null>(null)
  const act = useAction(() => undefined)
  return (
    <details className="card">
      <summary>값을 바꿔 모델 확인</summary>
      {KNOBS.map((k) => (
        <label key={k} className="knob">{town.features[k]}
          <input type="range" min={0} max={30} value={v[k]} onChange={(e) => setV({ ...v, [k]: Number(e.target.value) })} /><output>{v[k]}</output>
        </label>
      ))}
      <button disabled={act.busy} onClick={() => act.run(async () => setR(await api.score(v)))}>계산하기</button>
      <ErrorNote text={act.error} />
      {r && <div aria-live="polite"><p>가상 관측 100건 가운데 <b>{Math.round(r.index * 100)}건</b>보다 특이한 조합입니다.</p><Reasons why={r.why} /></div>}
    </details>
  )
}

function Patrol({ api, s, act }: { api: Backend; s: SchoolState; act: ReturnType<typeof useAction> }) {
  const plan = town.patrol.plans.ortools
  const planned = s.patrols.filter((p) => p.status === 'planned').sort((a, b) => a.id - b.id)
  const done = s.patrols.filter((p) => p.status === 'done')
  const stops = planned.map((p) => p.edge_id)
  const [fly, setFly] = useState(false)
  return (
    <>
      <h2>가상 드론 순찰</h2>
      <section className="card">
        <p>{town.patrol.budget_s / 60}분 안에 돌 수 있는 {plan.order.length}곳을 순서대로 고릅니다. 화면 속 점만 움직이며 실제 기기와 연결되지 않습니다.</p>
        <Flight stops={stops.length ? stops : plan.order} run={fly} end={() => setFly(false)} />
        <div className="row wrap">
          <button className="primary" disabled={act.busy} onClick={() => act.run(() => api.planPatrol(plan.order))}>{planned.length ? '계획 다시 만들기' : '순찰 계획 만들기'}</button>
          <button disabled={!planned.length || fly} onClick={() => setFly(true)}>모의 비행</button>
        </div>
        {planned.length > 0 && (
          <ul className="patrols">{planned.map((p, i) => (
            <li key={p.id}><b>{i + 1}. {edgeName(p.edge_id)}</b>
              <span className="row">{(Object.keys(NOTE) as PatrolNote[]).map((n) => <button key={n} disabled={act.busy} onClick={() => act.run(() => api.donePatrol(p.id, n))}>{NOTE[n]}</button>)}</span></li>
          ))}</ul>
        )}
        {done.length > 0 && <details><summary>확인 기록 {done.length}건</summary><ul className="plain">{done.map((p) => <li key={p.id}>{clock(p.done_at!)} {edgeName(p.edge_id)}, {NOTE[p.note!]}</li>)}</ul></details>}
      </section>
    </>
  )
}

function Flight({ stops, run, end }: { stops: string[]; run: boolean; end: () => void }) {
  const key = stops.join()
  const path = useMemo<[number, number][]>(() => {
    const base = town.nodes[town.places.school.node]
    return [base, ...key.split(',').filter(Boolean).map(mid), base]
  }, [key])
  const [pos, setPos] = useState<[number, number] | null>(null)
  useEffect(() => {
    if (!run) return
    const cum = path.map((_, i) => path.slice(1, i + 1).reduce((d, p, j) => d + Math.hypot(p[0] - path[j][0], p[1] - path[j][1]), 0))
    const total = cum[cum.length - 1]
    const ms = matchMedia('(prefers-reduced-motion: reduce)').matches ? 1 : 9000
    let id = 0
    let t0 = 0
    const step = (t: number) => {
      t0 ||= t
      const d = Math.min(1, (t - t0) / ms) * total
      const i = Math.max(1, cum.findIndex((c) => c >= d))
      const f = (d - cum[i - 1]) / (cum[i] - cum[i - 1] || 1)
      setPos([path[i - 1][0] + (path[i][0] - path[i - 1][0]) * f, path[i - 1][1] + (path[i][1] - path[i - 1][1]) * f])
      if (d < total) id = requestAnimationFrame(step)
      else { setPos(null); end() }
    }
    id = requestAnimationFrame(step)
    return () => cancelAnimationFrame(id)
  }, [run, path, end])
  return <TownMap label="가상 순찰 순서" stops={stops} path={path} drone={pos} risk={false} dest="home" />
}
