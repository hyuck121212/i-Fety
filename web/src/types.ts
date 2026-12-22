export type Role = 'student' | 'parent' | 'school'
export type RouteKind = 'shortest' | 'reference'
export type Reason = 'lost' | 'uneasy' | 'hurt' | 'other'
export type Reply = 'coming' | 'calling' | 'checking'
export type Resolution = 'met' | 'called' | 'false_alarm'
export type PatrolNote = 'clear' | 'obstacle' | 'traffic'

export interface Route {
  kind: RouteKind; nodes: string[]; edges: string[]; length_m: number; crossings: number
  exposure: number; mean_risk: number | null; unknown_ratio: number
}
export interface Trip {
  id: number; status: 'active' | 'arrived' | 'cancelled'; started_at: number; last_checkin_at: number | null
  ended_at: number | null; stale: boolean; destination?: string; route_kind?: RouteKind; step?: number
}
export interface Receipt { role: Role; name: string; delivered_at: number | null; acked_at: number | null; reply: Reply | null }
export interface Sos {
  id: number; student: string; reason: Reason; status: 'open' | 'acknowledged' | 'resolved' | 'cancelled'
  created_at: number; closed_at: number | null; resolution: Resolution | null; receipts: Receipt[]
}
export interface Ev { id: number; kind: string; at: number; actor_role: Role; detail: string | null }
export interface Patrol { id: number; edge_id: string; status: 'planned' | 'done'; note: PatrolNote | null; created_at: number; done_at: number | null }
export interface StudentState { now: number; name: string; trip: Trip | null; share_until: number | null; events: Ev[]; sos: Sos[]; guardians: string[] }
export interface Child { id: number; name: string; share_until: number | null; trip: Trip | null; events: Ev[]; sos: Sos[] }
export interface ParentState { now: number; name: string; children: Child[] }
export interface SchoolState { now: number; name: string; sos: Sos[]; patrols: Patrol[] }
export interface Why { feature: string; share: number; value: number; typical: number }
export interface Score { index: number; why: Why[]; trained_on: string }

export type Link = 'connecting' | 'online' | 'offline'

/** 화면은 이 인터페이스만 안다. 서버 연동판과 브라우저 시연판이 각각 구현한다. */
export interface Backend {
  readonly live: boolean
  login(role: Role, login: string, password: string): Promise<void>
  resume(role: Role): Promise<boolean>
  logout(): Promise<void>
  state<T>(): Promise<T>
  subscribe(onChange: () => void, onLink: (l: Link) => void): () => void
  routes(dest: string): Promise<Route[]>
  startTrip(dest: string, kind: RouteKind): Promise<void>
  trip(action: 'checkin' | 'arrive' | 'cancel'): Promise<void>
  share(minutes: 15 | 30 | 60 | null): Promise<void>
  sendSos(key: string, reason: Reason): Promise<void>
  cancelSos(id: number): Promise<void>
  ack(id: number, reply: Reply): Promise<void>
  resolve(id: number, r: Resolution): Promise<void>
  linkCode(): Promise<string>
  link(code: string): Promise<void>
  unlink(id: number): Promise<void>
  erase(): Promise<void>
  planPatrol(edges: string[]): Promise<void>
  donePatrol(id: number, note: PatrolNote): Promise<void>
  score(counts: Record<string, number>): Promise<Score>
}
