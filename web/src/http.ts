import type { Backend, Link, Role, Route, Score } from './types'

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message) }
}

export class HttpBackend implements Backend {
  readonly live = true
  private role: Role = 'student'
  private csrf = ''

  private async call<T = unknown>(method: string, path: string, body?: unknown, wait = 8000): Promise<T> {
    let r: Response
    try {
      r = await fetch('/api' + path, {
        method, headers: { 'X-Role': this.role, 'X-CSRF': this.csrf, ...(body ? { 'Content-Type': 'application/json' } : {}) },
        body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(wait),
      })
    } catch {
      throw new ApiError(0, '서버에 연결하지 못했습니다.')
    }
    const j = await r.json().catch(() => null)
    if (!r.ok) throw new ApiError(r.status, typeof j?.detail === 'string' ? j.detail : '요청을 처리하지 못했습니다.')
    return j as T
  }

  async login(role: Role, login: string, password: string) {
    this.role = role
    this.csrf = (await this.call<{ csrf: string }>('POST', '/login', { login, password, role })).csrf
  }
  async resume(role: Role) {
    this.role = role
    try {
      this.csrf = (await this.call<{ csrf: string }>('GET', '/session')).csrf
      return true
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return false
      throw e
    }
  }
  async logout() { await this.call('POST', '/logout') }
  state<T>() { return this.call<T>('GET', '/state') }

  subscribe(onChange: () => void, onLink: (l: Link) => void) {
    const SILENT_MS = 35_000 // 서버는 15초마다 ping 을 보낸다. 두 번 넘게 놓치면 끊긴 것으로 본다
    let es: EventSource
    let ok = false
    let heard = Date.now()
    const down = () => { ok = false; onLink('offline') }
    const open = () => {
      es = new EventSource(`/api/stream?role=${this.role}`)
      const alive = () => { heard = Date.now() }
      es.addEventListener('hello', () => { alive(); ok = true; onLink('online'); onChange() })
      es.addEventListener('changed', () => { alive(); onChange() })
      es.addEventListener('ping', alive)
      es.onerror = down
    }
    const reopen = () => { es.close(); heard = Date.now(); open() }
    open()
    addEventListener('offline', down)
    addEventListener('online', reopen)
    const t = setInterval(() => {
      if (ok && Date.now() - heard > SILENT_MS) down()
      if (ok) return
      onChange() // 스트림이 끊긴 동안에는 5초마다 직접 확인한다
      if (es.readyState === EventSource.CLOSED || Date.now() - heard > SILENT_MS) reopen()
    }, 5000)
    return () => { es.close(); clearInterval(t); removeEventListener('offline', down); removeEventListener('online', reopen) }
  }
  async routes(dest: string) { return (await this.call<{ options: Route[] }>('GET', `/routes?dest=${encodeURIComponent(dest)}`)).options }
  async startTrip(destination: string, route_kind: string) { await this.call('POST', '/trips', { destination, route_kind }) }
  async trip(a: string) { await this.call('POST', `/trips/current/${a}`) }
  async share(m: number | null) { await (m ? this.call('PUT', '/share', { minutes: m, consent: true }) : this.call('DELETE', '/share')) }
  async sendSos(key: string, reason: string) { await this.call('POST', '/sos', { key, reason }) }
  async cancelSos(id: number) { await this.call('POST', `/sos/${id}/cancel`) }
  async ack(id: number, reply: string) { await this.call('POST', `/sos/${id}/ack`, { reply }) }
  async resolve(id: number, resolution: string) { await this.call('POST', `/sos/${id}/resolve`, { resolution }) }
  async linkCode() { return (await this.call<{ code: string }>('POST', '/link-code')).code }
  async link(code: string) { await this.call('POST', '/links', { code }) }
  async unlink(id: number) { await this.call('DELETE', `/links/${id}`) }
  async erase() { await this.call('DELETE', '/my-history') }
  async planPatrol(edges: string[]) { await this.call('POST', '/patrols', { edges }) }
  async donePatrol(id: number, note: string) { await this.call('POST', `/patrols/${id}/done`, { note }) }
  /** 서버를 켠 직후에는 모델을 읽느라 오래 걸릴 수 있어 더 기다린다. */
  score(counts: Record<string, number>) { return this.call<Score>('POST', '/analysis/score', { counts }, 60_000) }
}
