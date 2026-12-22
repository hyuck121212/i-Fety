import { useEffect, useRef, type ReactNode } from 'react'
import { clock, detail, EVENT, REASON, REPLY, RESOLUTION, WHO } from './labels'
import { edgeById, level, LEVEL_LABEL, town } from './town'
import type { Ev, Link, Sos } from './types'

export const Penguin = ({ size = 120, alt = '' }: { size?: number; alt?: string }) => (
  <img className="penguin" src="./penguin.png" width={size} height={size} alt={alt} />
)

export function LinkState({ link, syncedAt, live }: { link: Link; syncedAt: number | null; live: boolean }) {
  if (!live) return <span className="link">이 브라우저에서만 동작</span>
  const text = link === 'online' ? '서버 연결됨' : link === 'connecting' ? '연결 중' : `연결 끊김${syncedAt ? `, ${clock(syncedAt)} 기준` : ''}`
  return <span className={`link ${link}`} role="status">{text}</span>
}

export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current!
    d.showModal()
    return () => d.close()
  }, [])
  return (
    <dialog ref={ref} className="sheet" aria-label={title} onCancel={(e) => { e.preventDefault(); onClose() }}>
      <div className="row between"><h2>{title}</h2><button className="ghost" onClick={onClose}>닫기</button></div>
      {children}
    </dialog>
  )
}

export const ErrorNote = ({ text, retry }: { text: string | null; retry?: () => void }) =>
  text ? <div className="error" role="alert">{text}{retry && <button className="ghost" onClick={retry}>다시 시도</button>}</div> : null

interface MapProps {
  label: string; route?: string[]; other?: string[]; at?: string; dest?: string; picked?: string | null
  onPick?: (id: string) => void; stops?: string[]; drone?: [number, number] | null; path?: [number, number][]; risk?: boolean
}
const line = (id: string) => {
  const e = edgeById.get(id)!
  const [p, q] = [town.nodes[e.a], town.nodes[e.b]]
  return { x1: p[0], y1: p[1], x2: q[0], y2: q[1] }
}

export function TownMap({ label, route, other, at, dest, picked, onPick, stops, drone, path, risk = true }: MapProps) {
  const pin = (key: string) => {
    const p = town.places[key]
    const [x, y] = town.nodes[p.node]
    const right = x > town.width - 160
    return (
      <g key={key} className="place">
        <circle cx={x} cy={y} r={11} />
        <text x={right ? x - 18 : x + 18} y={key === 'island' ? y + 44 : y - 14} textAnchor={right ? 'end' : 'start'}>{p.label}</text>
      </g>
    )
  }
  return (
    <figure className="map">
      <svg viewBox={`0 0 ${town.width} ${town.height}`} role={onPick ? 'group' : 'img'} aria-label={label}>
        {town.edges.map((e) => <line key={e.id} {...line(e.id)} className={`road ${e.kind}`} />)}
        {risk && town.edges.map((e) => <line key={e.id} {...line(e.id)} className={`lv ${e.walkable ? level(e.risk) : 'closed'}`} />)}
        {town.edges.filter((e) => e.crossing).map((e) => {
          const l = line(e.id)
          return <line key={e.id} {...l} className="cross" />
        })}
        {other?.map((id) => <line key={id} {...line(id)} className="route other" />)}
        {route?.map((id) => <line key={id} {...line(id)} className="route" />)}
        {path && <polyline points={path.map((p) => p.join()).join(' ')} className="flight" />}
        {stops?.map((id, i) => {
          const l = line(id)
          return (
            <g key={id} className="stop" transform={`translate(${(l.x1 + l.x2) / 2} ${(l.y1 + l.y2) / 2})`}>
              <circle r={17} /><text textAnchor="middle" dy={7}>{i + 1}</text>
            </g>
          )
        })}
        {onPick && town.edges.filter((e) => e.walkable).map((e) => (
          <line key={e.id} {...line(e.id)} className={`hit ${picked === e.id ? 'on' : ''}`} tabIndex={0} role="button"
            aria-label={`${e.kind === 'main' ? '큰길' : '골목'} ${Number(e.id.slice(1)) + 1}, ${LEVEL_LABEL[level(e.risk)]}`} aria-pressed={picked === e.id}
            onClick={() => onPick(e.id)} onKeyDown={(k) => { if (k.key === 'Enter' || k.key === ' ') { k.preventDefault(); onPick(e.id) } }} />
        ))}
        {(dest ? ['school', dest] : Object.keys(town.places)).map(pin)}
        {at && <g className="here" transform={`translate(${town.nodes[at].join(' ')})`}><circle r={20} /><circle r={9} /></g>}
        {drone && <g className="drone" transform={`translate(${drone.join(' ')})`}><path d="M-16-12 16 12M16-12-16 12" /><circle r={8} /></g>}
      </svg>
      {risk && (
        <figcaption className="legend">
          {(['low', 'mid', 'high', 'none'] as const).map((k) => <span key={k}><i className={`key ${k}`} />{LEVEL_LABEL[k]}</span>)}
        </figcaption>
      )}
    </figure>
  )
}

export function Timeline({ events }: { events: Ev[] }) {
  if (!events.length) return <p className="muted">아직 기록이 없어요.</p>
  return (
    <ol className="timeline">
      {events.map((e) => (
        <li key={e.id} className={e.kind.startsWith('sos') ? 'alert' : ''}>
          <time>{clock(e.at)}</time>
          <span>{WHO[e.actor_role]} · {EVENT[e.kind] ?? e.kind}{e.detail && <small> {detail(e.detail)}</small>}</span>
        </li>
      ))}
    </ol>
  )
}

const STATUS = { open: '확인 기다리는 중', acknowledged: '확인함', resolved: '마무리됨', cancelled: '취소됨' } as const

export function SosCard({ sos, children }: { sos: Sos; children?: ReactNode }) {
  return (
    <section className={`card sos ${sos.status}`} aria-label="도움 요청">
      <div className="row between"><h3>{sos.student} · {REASON[sos.reason]}</h3><span className="tag">{STATUS[sos.status]}</span></div>
      <ul className="receipts">
        <li className="done"><b>서버 접수</b><span>{clock(sos.created_at)}</span></li>
        {sos.receipts.map((r) => (
          <li key={r.role + r.name} className={r.acked_at ? 'done' : r.delivered_at ? 'half' : ''}>
            <b>{WHO[r.role]}</b>
            <span>{r.acked_at ? `확인 ${clock(r.acked_at)}${r.reply ? `, ${REPLY[r.reply]}` : ''}` : r.delivered_at ? `화면에 전달 ${clock(r.delivered_at)}, 확인 전` : '아직 전달되지 않음'}</span>
          </li>
        ))}
      </ul>
      {sos.resolution && <p className="muted">{RESOLUTION[sos.resolution]}</p>}
      {children}
    </section>
  )
}
