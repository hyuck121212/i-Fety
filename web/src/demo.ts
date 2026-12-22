import { options, NoRoute } from './routing'
import { town } from './town'
import type { Backend, Ev, Link, Patrol, PatrolNote, Reason, Receipt, Reply, Resolution, Role, RouteKind, Score, Sos, Trip } from './types'

interface Store {
  trip: Trip | null; share: number | null; events: Ev[]; sos: (Sos & { key: string })[]; patrols: Patrol[]
  rev: number; linked: boolean; code: { value: string; until: number } | null; seq: number
}
const KEY = 'ifety-demo'
const empty = (): Store => ({ trip: null, share: null, events: [], sos: [], patrols: [], rev: 0, linked: true, code: null, seq: 1 })
const now = () => Date.now() / 1000

/** 서버 없이 브라우저 저장소와 탭 간 메시지로 같은 규칙을 흉내 낸다. 데이터는 이 브라우저를 벗어나지 않는다. */
export class DemoBackend implements Backend {
  readonly live = false
  private role: Role = 'student'
  private ch = new BroadcastChannel(KEY)
  private listeners = new Set<() => void>()
  private latest: Store | null = null
  constructor() {
    // 탭 간 메시지가 localStorage 전파보다 먼저 올 수 있어 상태를 메시지에 담고 rev 가 큰 쪽을 쓴다
    this.ch.onmessage = (e: MessageEvent<Store>) => { this.latest = e.data; this.listeners.forEach((f) => f()) }
  }

  private read(): Store {
    let s = empty()
    try { s = { ...s, ...JSON.parse(localStorage.getItem(KEY) ?? '{}') } } catch { /* 저장소가 깨졌으면 새로 시작 */ }
    return this.latest && this.latest.rev > s.rev ? structuredClone(this.latest) : s
  }
  private write(f: (s: Store) => void) {
    const s = this.read()
    f(s)
    s.rev++
    localStorage.setItem(KEY, JSON.stringify(s))
    this.ch.postMessage(s)
    this.listeners.forEach((g) => g())
  }
  private log(s: Store, kind: string, detail: string | null = null) {
    s.events = [{ id: s.seq++, kind, at: now(), actor_role: this.role, detail }, ...s.events].slice(0, 30)
  }
  async login(role: Role) { this.role = role }
  async resume(role: Role) { this.role = role; return true }
  async logout() {}

  async state<T>(): Promise<T> {
    let s = this.read()
    const mine = (r: Receipt) => r.role === this.role && !r.delivered_at
    if (this.role !== 'student' && s.sos.some((x) => x.receipts.some(mine))) {
      this.write((d) => d.sos.forEach((x) => x.receipts.filter(mine).forEach((r) => { r.delivered_at = now() })))
      s = this.read()
    }
    const share = s.share && s.share > now() ? s.share : null
    const trip = s.trip && { ...s.trip, stale: s.trip.status === 'active' && now() - (s.trip.last_checkin_at ?? s.trip.started_at) > 120 }
    const hidden = trip && { ...trip, destination: undefined, step: undefined, route_kind: undefined }
    const body = this.role === 'student'
      ? { name: '펭이', trip, share_until: share, events: s.events, sos: s.sos, guardians: s.linked ? ['펭이 보호자'] : [] }
      : this.role === 'parent'
        ? { name: '펭이 보호자', children: s.linked ? [{ id: 1, name: '펭이', share_until: share, trip: share ? trip : hidden, events: s.events, sos: s.sos.filter((x) => x.receipts.some((r) => r.role === 'parent')) }] : [] }
        : { name: '펭귄초 안전담당', sos: s.sos, patrols: s.patrols }
    return { now: now(), ...body } as T
  }
  subscribe(onChange: () => void, onLink: (l: Link) => void) {
    this.listeners.add(onChange)
    onLink('online')
    onChange()
    return () => { this.listeners.delete(onChange) }
  }
  async routes(dest: string) {
    try {
      return options(town.nodes, town.edges, town.places.school.node, town.places[dest].node, town.weights.reference)
    } catch (e) {
      if (e instanceof NoRoute) throw new Error('이어진 보행 경로가 없습니다.')
      throw e
    }
  }
  async startTrip(destination: string, route_kind: RouteKind) {
    await this.routes(destination)
    this.write((s) => {
      if (s.trip?.status === 'active') throw new Error('이미 귀가 중입니다.')
      s.trip = { id: s.seq++, status: 'active', destination, route_kind, step: 0, started_at: now(), last_checkin_at: null, ended_at: null, stale: false }
      this.log(s, 'trip_started')
    })
  }
  async trip(a: 'checkin' | 'arrive' | 'cancel') {
    const t = this.read().trip
    if (t?.status !== 'active') throw new Error('진행 중인 귀가가 없습니다.')
    const all = await this.routes(t.destination!)
    const last = (all.find((o) => o.kind === t.route_kind) ?? all[0]).nodes.length - 1
    this.write((s) => {
      if (a === 'checkin') s.trip = { ...s.trip!, last_checkin_at: now(), step: Math.min((s.trip!.step ?? 0) + 1, last) }
      else {
        s.trip = { ...s.trip!, status: a === 'arrive' ? 'arrived' : 'cancelled', ended_at: now() }
        s.share = null
      }
      this.log(s, { checkin: 'checkin', arrive: 'trip_arrived', cancel: 'trip_cancelled' }[a])
    })
  }
  async share(m: number | null) {
    this.write((s) => {
      if (m && s.trip?.status !== 'active') throw new Error('귀가 중에만 공유할 수 있습니다.')
      s.share = m ? now() + m * 60 : null
      this.log(s, m ? 'share_on' : 'share_off', m ? `${m}분` : null)
    })
  }
  async sendSos(key: string, reason: Reason) {
    this.write((s) => {
      if (s.sos.some((x) => x.key === key || x.status === 'open' || x.status === 'acknowledged')) return
      const to: [Role, string][] = [...(s.linked ? [['parent', '펭이 보호자'] as [Role, string]] : []), ['school', '펭귄초 안전담당']]
      const receipts = to.map(([role, name]) => ({ role, name, delivered_at: null, acked_at: null, reply: null }))
      s.sos = [{ id: s.seq++, key, student: '펭이', reason, status: 'open' as const, created_at: now(), closed_at: null, resolution: null, receipts }, ...s.sos].slice(0, 20)
      this.log(s, 'sos_sent', reason)
    })
  }
  private open(s: Store, id: number) {
    const x = s.sos.find((q) => q.id === id)
    if (!x || x.status === 'resolved' || x.status === 'cancelled') throw new Error('이미 끝난 요청입니다.')
    return x
  }
  async cancelSos(id: number) {
    this.write((s) => { Object.assign(this.open(s, id), { status: 'cancelled', closed_at: now() }); this.log(s, 'sos_cancelled') })
  }
  async ack(id: number, reply: Reply) {
    this.write((s) => {
      const x = this.open(s, id)
      const r = x.receipts.find((q) => q.role === this.role)!
      r.acked_at ??= now()
      r.reply = reply
      x.status = 'acknowledged'
      this.log(s, 'sos_acked', reply)
    })
  }
  async resolve(id: number, resolution: Resolution) {
    this.write((s) => {
      const x = this.open(s, id)
      if (x.status !== 'acknowledged') throw new Error('먼저 확인한 요청만 종결할 수 있습니다.')
      Object.assign(x, { status: 'resolved', closed_at: now(), resolution })
      this.log(s, 'sos_resolved', resolution)
    })
  }
  async linkCode() {
    const abc = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'
    const value = Array.from(crypto.getRandomValues(new Uint32Array(8)), (n) => abc[n % abc.length]).join('')
    this.write((s) => { s.code = { value, until: now() + 600 } })
    return value
  }
  async link(code: string) {
    this.write((s) => {
      if (!s.code || s.code.value !== code.toUpperCase() || s.code.until < now()) throw new Error('코드가 틀렸거나 만료되었습니다.')
      s.code = null
      s.linked = true
      for (const x of s.sos) if ((x.status === 'open' || x.status === 'acknowledged') && !x.receipts.some((r) => r.role === 'parent')) x.receipts.unshift({ role: 'parent', name: '펭이 보호자', delivered_at: null, acked_at: null, reply: null })
      this.log(s, 'guardian_linked')
    })
  }
  async unlink() { this.write((s) => { s.linked = false }) }
  async erase() {
    this.write((s) => {
      if (s.sos.some((x) => x.status === 'open' || x.status === 'acknowledged')) throw new Error('처리 중인 도움 요청이 있어 지울 수 없습니다.')
      Object.assign(s, { trip: null, share: null, events: [], sos: [] })
    })
  }
  async planPatrol(edges: string[]) {
    this.write((s) => {
      s.patrols = [...edges.map((edge_id) => ({ id: s.seq++, edge_id, status: 'planned' as const, note: null, created_at: now(), done_at: null })), ...s.patrols.filter((p) => p.status === 'done')].slice(0, 30)
    })
  }
  async donePatrol(id: number, note: PatrolNote) {
    this.write((s) => { s.patrols = s.patrols.map((p) => (p.id === id ? { ...p, status: 'done', note, done_at: now() } : p)) })
  }
  async score(): Promise<Score> { throw new Error('서버 실행판에서 쓸 수 있습니다.') }
}
