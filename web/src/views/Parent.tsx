import { useState } from 'react'
import { ago, clock, REPLY, RESOLUTION } from '../labels'
import { ErrorNote, LinkState, SosCard, Timeline, TownMap } from '../parts'
import { options } from '../routing'
import { town } from '../town'
import type { Backend, Child, ParentState, Reply, Resolution, Sos } from '../types'
import { useAction, useLive } from '../useLive'

export function ParentView({ api, leave }: { api: Backend; leave: () => void }) {
  const { data: s, link, syncedAt, refresh, tick } = useLive<ParentState>(api)
  const act = useAction(refresh)
  const [code, setCode] = useState('')
  if (!s) return <main className="phone"><p className="muted">{link === 'offline' ? '서버에 연결하지 못했습니다. 다시 연결하고 있습니다.' : '불러오는 중'}</p></main>
  return (
    <main className="phone wide">
      <header className="top">
        <a href="#/" className="back">처음으로</a>
        <LinkState link={link} syncedAt={syncedAt} live={api.live} />
        <button className="ghost" onClick={leave}>나가기</button>
      </header>
      {link === 'offline' && <div className="error" role="alert">지금 화면은 최신이 아닐 수 있습니다. 급하면 아이에게 직접 연락하세요.</div>}
      {s.children.map((c) => <ChildCard key={c.id} api={api} c={c} tick={tick} act={act} />)}
      {!s.children.length && <section className="card"><h1>연결된 자녀가 없습니다</h1><p>학생 화면의 설정에서 만든 연결 코드를 입력하세요.</p></section>}
      <form className="card" onSubmit={(e) => { e.preventDefault(); void act.run(() => api.link(code.trim())).then((ok) => ok && setCode('')) }}>
        <label>연결 코드로 자녀 추가
          <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} maxLength={8} minLength={8} required autoComplete="off" />
        </label>
        <button disabled={act.busy || code.length !== 8}>연결하기</button>
      </form>
      <ErrorNote text={act.error} />
    </main>
  )
}

const HEAD = { active: '귀가 중', arrived: '도착', cancelled: '귀가 취소' } as const

function ChildCard({ api, c, tick, act }: { api: Backend; c: Child; tick: number; act: ReturnType<typeof useAction> }) {
  const open = c.sos.find((x) => x.status === 'open' || x.status === 'acknowledged')
  const t = c.trip
  const last = t && (t.last_checkin_at ?? t.started_at)
  const stale = t?.status === 'active' && last !== null && tick - last! > 120
  return (
    <>
      {open && <SosCard sos={open}><SosActions sos={open} role="parent" act={act} api={api} /></SosCard>}
      <section className="card">
        <div className="row between"><h1>{c.name}</h1><span className={`tag ${t?.status ?? ''}`}>{t ? HEAD[t.status] : '귀가 전'}</span></div>
        {t && (
          <ol className="steps" aria-label="귀가 단계">
            <li className="done">출발<small>{clock(t.started_at)}</small></li>
            <li className={t.last_checkin_at ? 'done' : ''}>중간 확인<small>{t.last_checkin_at ? clock(t.last_checkin_at) : '아직'}</small></li>
            <li className={t.status === 'arrived' ? 'done' : ''}>도착<small>{t.status === 'arrived' ? clock(t.ended_at!) : '아직'}</small></li>
          </ol>
        )}
        {stale && <p className="warn">마지막 알림이 {ago(last!, tick)}입니다. 지금 상태는 알 수 없으니 직접 연락해 보세요.</p>}
        {t?.status === 'active' && (c.share_until && t.destination ? <Where c={c} /> : <p className="muted">위치는 아이가 공유를 켰을 때만 보입니다.</p>)}
      </section>
      <section className="card"><h2>기록</h2><Timeline events={c.events} /></section>
      <button className="ghost" disabled={act.busy} onClick={() => act.run(() => api.unlink(c.id))}>{c.name} 연결 해제</button>
    </>
  )
}

function Where({ c }: { c: Child }) {
  const { destination, route_kind, step } = c.trip!
  const all = options(town.nodes, town.edges, town.places.school.node, town.places[destination!].node, town.weights.reference)
  const r = all.find((x) => x.kind === route_kind) ?? all[0]
  return (
    <>
      <p>{town.places[destination!].label}까지 이동 중, {clock(c.share_until!)}까지 공유</p>
      <TownMap label="가상 위치" route={r.edges} at={r.nodes[step ?? 0]} dest={destination} risk={false} />
    </>
  )
}

export function SosActions({ sos, role, act, api }: { sos: Sos; role: 'parent' | 'school'; act: ReturnType<typeof useAction>; api: Backend }) {
  const mine = sos.receipts.find((r) => r.role === role)
  return (
    <>
      {!mine?.acked_at && <>
        <p>확인을 누르면 학생과 다른 담당자에게 답이 보입니다.</p>
        <div className="row wrap">{(Object.keys(REPLY) as Reply[]).map((k) => <button key={k} className="primary" disabled={act.busy} onClick={() => act.run(() => api.ack(sos.id, k))}>{REPLY[k]}</button>)}</div>
      </>}
      {mine?.acked_at && <>
        <p>학생의 상태를 직접 확인한 뒤 마무리하세요.</p>
        <div className="row wrap">{(Object.keys(RESOLUTION) as Resolution[]).map((k) => <button key={k} disabled={act.busy} onClick={() => act.run(() => api.resolve(sos.id, k))}>{RESOLUTION[k]}</button>)}</div>
      </>}
    </>
  )
}
