import { useCallback, useEffect, useState } from 'react'
import { ago, REASON } from '../labels'
import { ErrorNote, LinkState, Penguin, Sheet, SosCard, Timeline, TownMap } from '../parts'
import { town } from '../town'
import type { Backend, Reason, Route, RouteKind, StudentState } from '../types'
import { useAction, useLive } from '../useLive'

const KIND: Record<RouteKind, string> = { shortest: '가장 짧은 길', reference: '참고 길' }

export function StudentView({ api, leave }: { api: Backend; leave: () => void }) {
  const { data: s, link, syncedAt, refresh, tick } = useLive<StudentState>(api)
  const act = useAction(refresh)
  const [sheet, setSheet] = useState<'sos' | 'settings' | null>(null)
  if (!s) return <main className="phone"><p className="muted">{link === 'offline' ? '서버에 연결하지 못했어요. 다시 연결하고 있어요.' : '불러오는 중'}</p></main>
  const active = s.trip?.status === 'active' ? s.trip : null
  const open = s.sos.find((x) => x.status === 'open' || x.status === 'acknowledged')
  return (
    <main className="phone">
      <header className="top">
        <a href="#/" className="back">처음으로</a>
        <LinkState link={link} syncedAt={syncedAt} live={api.live} />
        <button className="ghost" onClick={() => setSheet('settings')}>설정</button>
      </header>
      {open && (
        <SosCard sos={open}>
          <p className="muted">많이 위험하면 가까운 어른이나 112, 119에 먼저 알려요.</p>
          <button disabled={act.busy} onClick={() => act.run(() => api.cancelSos(open.id))}>괜찮아졌어요, 요청 취소</button>
        </SosCard>
      )}
      {active ? <Walking api={api} s={s} tick={tick} act={act} /> : <Choose api={api} s={s} act={act} />}
      <ErrorNote text={act.error} />
      {!open && <div className="sosbar"><button className="danger big" onClick={() => setSheet('sos')}>도움 요청</button></div>}
      {sheet === 'sos' && <SosSheet api={api} close={() => { setSheet(null); void refresh() }} />}
      {sheet === 'settings' && <Settings api={api} s={s} close={() => setSheet(null)} leave={leave} refresh={refresh} />}
    </main>
  )
}

type Act = ReturnType<typeof useAction>

function Choose({ api, s, act }: { api: Backend; s: StudentState; act: Act }) {
  const [dest, setDest] = useState<string | null>(null)
  const [routes, setRoutes] = useState<Route[] | null>(null)
  const [pick, setPick] = useState(0)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback((d: string) => {
    setDest(d); setRoutes(null); setErr(null)
    api.routes(d).then((r) => { setRoutes(r); setPick(r.length - 1) }).catch((e: Error) => setErr(e.message))
  }, [api])
  const r = routes?.[pick]
  return (
    <>
      <section className="greet">
        <Penguin size={132} />
        <div><h1>{s.trip?.status === 'arrived' ? '잘 도착했어요!' : `${s.name}, 안녕!`}</h1><p>어디로 갈까요?</p></div>
      </section>
      <div className="dests" role="group" aria-label="목적지">
        {Object.entries(town.places).filter(([k]) => k !== 'school').map(([k, p]) => (
          <button key={k} aria-pressed={dest === k} onClick={() => load(k)}>{p.label}</button>
        ))}
      </div>
      {err && <ErrorNote text={err === '이어진 보행 경로가 없습니다.' ? '걸어서 갈 수 있는 길을 찾지 못했어요. 다른 곳을 골라 주세요.' : err} />}
      {r && dest && (
        <section className="card">
          <div className="options" role="radiogroup" aria-label="길 선택">
            {routes!.map((o, i) => (
              <button key={o.kind} role="radio" aria-checked={pick === i} onClick={() => setPick(i)}>
                <b>{KIND[o.kind]}</b>
                <span>{o.length_m}m · 횡단 {o.crossings}번</span>
                <small>{o.unknown_ratio > 0 ? `자료 없는 길 ${Math.round(o.unknown_ratio * 100)}%` : '전체 구간 자료 있음'}</small>
              </button>
            ))}
          </div>
          {routes!.length > 1
            ? <p>{compare(routes![0], routes![1])}</p>
            : <p>이번에는 짧은 길과 참고 길이 같아요.</p>}
          <TownMap label={`${KIND[r.kind]} 미리보기`} route={r.edges} other={routes!.find((_, i) => i !== pick)?.edges} dest={dest} />
          <p className="muted">안전을 보장하는 길은 아니에요. 신호와 주변을 꼭 살펴요.</p>
          <button className="primary big" disabled={act.busy} onClick={() => act.run(() => api.startTrip(dest, r.kind))}>이 길로 출발하기</button>
        </section>
      )}
    </>
  )
}

const compare = (a: Route, b: Route) => {
  const more = b.length_m - a.length_m
  const less = a.exposure ? Math.round((1 - b.exposure / a.exposure) * 100) : 0
  return `참고 길은 ${more > 0 ? `${more}m 더 걷고` : '거리가 비슷하고'}, 특이 구간 지표가 ${less > 0 ? `${less}% 낮아요` : '비슷해요'}.`
}

function Walking({ api, s, tick, act }: { api: Backend; s: StudentState; tick: number; act: Act }) {
  const t = s.trip!
  const [route, setRoute] = useState<Route | null>(null)
  useEffect(() => {
    let on = true
    api.routes(t.destination!).then((r) => on && setRoute(r.find((x) => x.kind === t.route_kind) ?? r[0])).catch(() => undefined)
    return () => { on = false }
  }, [api, t.destination, t.route_kind])
  const last = t.last_checkin_at ?? t.started_at
  return (
    <>
      <section className="greet walking">
        <Penguin size={120} />
        <div><h1>{town.places[t.destination!]?.label}까지 가는 중</h1><p>마지막 알림 {ago(last, tick)}</p></div>
      </section>
      <button className="primary big" disabled={act.busy} onClick={() => act.run(() => api.trip('checkin'))}>잘 가고 있어요</button>
      <button className="big" disabled={act.busy} onClick={() => act.run(() => api.trip('arrive'))}>도착했어요</button>
      <Share api={api} s={s} act={act} tick={tick} />
      <details className="card">
        <summary>멈춰 서서 지도 보기</summary>
        {route && <TownMap label="선택한 길과 내 위치" route={route.edges} at={route.nodes[t.step ?? 0]} dest={t.destination} risk={false} />}
      </details>
      <button className="ghost" disabled={act.busy} onClick={() => act.run(() => api.trip('cancel'))}>귀가 취소</button>
    </>
  )
}

function Share({ api, s, act, tick }: { api: Backend; s: StudentState; act: Act; tick: number }) {
  const [min, setMin] = useState<15 | 30 | 60>(15)
  const [ok, setOk] = useState(false)
  if (!s.guardians.length) return <p className="card muted">연결된 보호자가 없어요. 설정에서 연결 코드를 만들 수 있어요.</p>
  const until = s.share_until && s.share_until > tick ? s.share_until : null
  return (
    <section className="card">
      <div className="row between"><h2>위치 공유</h2><span className="tag">{until ? '켜짐' : '꺼짐'}</span></div>
      {until ? (
        <>
          <p>{s.guardians.join(', ')}에게 {Math.max(1, Math.round((until - tick) / 60))}분 더 보여요. 도착하면 자동으로 꺼져요.</p>
          <button disabled={act.busy} onClick={() => act.run(() => api.share(null))}>지금 끄기</button>
        </>
      ) : (
        <>
          <p className="muted">‘잘 가고 있어요’를 누를 때마다 지도 위 위치가 바뀌어요.</p>
          <div className="seg" role="radiogroup" aria-label="공유 시간">
            {([15, 30, 60] as const).map((m) => <button key={m} role="radio" aria-checked={min === m} onClick={() => setMin(m)}>{m}분</button>)}
          </div>
          <label className="check"><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} />{s.guardians.join(', ')}에게만 보여주는 데 동의해요</label>
          <button disabled={!ok || act.busy} onClick={() => act.run(() => api.share(min))}>공유 켜기</button>
        </>
      )}
    </section>
  )
}

/** 전송이 확인되기 전에는 성공으로 표시하지 않는다. 다시 보내도 같은 key 라서 한 건만 접수된다. */
function SosSheet({ api, close }: { api: Backend; close: () => void }) {
  const [key] = useState(() => crypto.randomUUID())
  const [reason, setReason] = useState<Reason | null>(null)
  const [phase, setPhase] = useState<'pick' | 'sending' | 'failed'>('pick')
  const send = async (r: Reason) => {
    setReason(r)
    setPhase('sending')
    try { await api.sendSos(key, r); close() } catch { setPhase('failed') }
  }
  return (
    <Sheet title="무슨 일이에요?" onClose={close}>
      {phase === 'pick' && <div className="reasons">{(Object.keys(REASON) as Reason[]).map((r) => <button key={r} className="big" onClick={() => send(r)}>{REASON[r]}</button>)}</div>}
      {phase === 'sending' && <p role="status">보내는 중이에요. 아직 전달되지 않았어요.</p>}
      {phase === 'failed' && (
        <div className="error" role="alert">
          <b>보내지 못했어요.</b><p>보호자와 학교에 전달되지 않았어요. 연결을 확인하고 다시 보내 주세요.</p>
          <button className="danger big" onClick={() => send(reason!)}>다시 보내기</button>
        </div>
      )}
      <p className="muted">연결된 보호자와 학교 화면에만 보여요. 경찰이나 소방서에는 신고되지 않아요.</p>
    </Sheet>
  )
}

function Settings({ api, s, close, leave, refresh }: { api: Backend; s: StudentState; close: () => void; leave: () => void; refresh: () => Promise<void> }) {
  const act = useAction(refresh)
  const [code, setCode] = useState<string | null>(null)
  const [sure, setSure] = useState(false)
  return (
    <Sheet title="설정" onClose={close}>
      <h3>보호자 연결</h3>
      <p>{s.guardians.length ? `${s.guardians.join(', ')}와 연결돼 있어요.` : '연결된 보호자가 없어요.'}</p>
      {code ? <p className="code" aria-label="연결 코드">{code}</p> : <button disabled={act.busy} onClick={() => act.run(async () => setCode(await api.linkCode()))}>연결 코드 만들기</button>}
      {code && <p className="muted">10분 안에 한 번만 쓸 수 있어요.</p>}
      <h3>내 기록</h3>
      <Timeline events={s.events.slice(0, 8)} />
      <p className="muted">기록은 7일 뒤 지워져요.</p>
      {sure
        ? <div className="row"><button className="danger" disabled={act.busy} onClick={() => act.run(() => api.erase()).then((ok) => ok && setSure(false))}>모두 지우기</button><button onClick={() => setSure(false)}>그만두기</button></div>
        : <button onClick={() => setSure(true)}>기록 지우기</button>}
      <ErrorNote text={act.error} />
      <hr /><button className="ghost" onClick={leave}>나가기</button>
    </Sheet>
  )
}
