import { beforeEach, expect, test, vi } from 'vitest'
import { DemoBackend } from './demo'
import type { ParentState, Role, SchoolState, StudentState } from './types'

const store = new Map<string, string>()
vi.stubGlobal('localStorage', { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => store.set(k, v) })
vi.stubGlobal('BroadcastChannel', class { onmessage = null; postMessage() {} })
const as = async (r: Role) => { const b = new DemoBackend(); await b.login(r); return b }
beforeEach(() => store.clear())

test('도움 요청이 접수, 전달, 확인, 마무리 순서로 바뀐다', async () => {
  const [st, pa, sc] = [await as('student'), await as('parent'), await as('school')]
  await st.sendSos('key-1', 'lost')
  await st.sendSos('key-1', 'lost')
  let s = await st.state<StudentState>()
  expect(s.sos).toHaveLength(1)
  expect(s.sos[0].receipts.every((r) => r.delivered_at === null)).toBe(true)
  await pa.state<ParentState>()
  s = await st.state<StudentState>()
  expect(s.sos[0].receipts.map((r) => r.delivered_at !== null)).toEqual([true, false])
  await expect(sc.resolve(s.sos[0].id, 'met')).rejects.toThrow('먼저 확인')
  await sc.ack(s.sos[0].id, 'checking')
  await pa.resolve(s.sos[0].id, 'called')
  expect((await sc.state<SchoolState>()).sos[0].status).toBe('resolved')
  await expect(sc.ack(s.sos[0].id, 'coming')).rejects.toThrow()
})

test('위치는 공유를 켠 동안에만 보호자에게 보이고 도착하면 꺼진다', async () => {
  const [st, pa] = [await as('student'), await as('parent')]
  await expect(st.share(15)).rejects.toThrow()
  await st.startTrip('home', 'reference')
  await expect(st.startTrip('home', 'reference')).rejects.toThrow('이미')
  const step = async () => (await pa.state<ParentState>()).children[0].trip?.step
  expect(await step()).toBeUndefined()
  await st.share(15)
  await st.trip('checkin')
  expect(await step()).toBe(1)
  await st.trip('arrive')
  expect(await step()).toBeUndefined()
})

test('이어지지 않은 곳은 경로 없음으로 끝난다', async () => {
  await expect((await as('student')).routes('island')).rejects.toThrow('경로가 없습니다')
})

test('연결 코드는 한 번만 쓸 수 있고 해제하면 보이지 않는다', async () => {
  const [st, pa] = [await as('student'), await as('parent')]
  await pa.unlink()
  expect((await pa.state<ParentState>()).children).toEqual([])
  await st.sendSos('late-link-1', 'lost')
  const code = await st.linkCode()
  await pa.link(code)
  const [kid] = (await pa.state<ParentState>()).children
  expect(kid.sos).toHaveLength(1) // 연결 전에 보낸 진행 중 요청도 보인다
  await expect(pa.link(code)).rejects.toThrow()
})
