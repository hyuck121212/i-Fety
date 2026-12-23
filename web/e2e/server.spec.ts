import { expect, test, type Browser, type Page } from '@playwright/test'

async function enter(browser: Browser, role: string, account: string, width = 390): Promise<Page> {
  const ctx = await browser.newContext({ viewport: { width, height: 844 } }) // 역할마다 분리된 브라우저 환경
  const p = await ctx.newPage()
  await p.goto(`/#/${role}`)
  await p.getByLabel('계정').selectOption(account)
  await p.getByRole('button', { name: '들어가기' }).click()
  await expect(p.getByText('서버 연결됨')).toBeVisible()
  return p
}

test.afterEach(async ({ browser }) => { for (const c of browser.contexts()) await c.close() })

test('세 역할이 서로 다른 브라우저에서 귀가와 도움 요청을 주고받는다', async ({ browser }) => {
  const st = await enter(browser, 'student', 'student1')
  const pa = await enter(browser, 'parent', 'parent1')
  const sc = await enter(browser, 'school', 'school1', 1280)

  await st.getByRole('button', { name: '우리 집' }).click()
  await st.getByRole('button', { name: '이 길로 출발하기' }).click()
  await expect(pa.getByText('귀가 중', { exact: true })).toBeVisible()
  await expect(pa.getByText('위치는 아이가 공유를 켰을 때만')).toBeVisible()

  await st.getByLabel(/보여주는 데 동의/).check()
  await st.getByRole('button', { name: '공유 켜기' }).click()
  await expect(pa.getByRole('img', { name: '아이 위치' })).toBeVisible()
  await st.getByRole('button', { name: '잘 가고 있어요' }).click()
  await expect(pa.getByText('잘 가고 있다고 알렸어요')).toBeVisible()

  await st.getByRole('button', { name: '도움 요청' }).click()
  await st.getByRole('button', { name: '길을 모르겠어요' }).click()
  await expect(st.getByText(/화면에 전달/).first()).toBeVisible()
  await expect(pa.getByText('펭이 · 길을 모르겠어요')).toBeVisible()
  await sc.getByRole('button', { name: '확인하고 있어요' }).click()
  await expect(st.getByText(/확인하고 있어요/).first()).toBeVisible()
  await expect(pa.getByText(/확인하고 있어요/).first()).toBeVisible()
  await pa.getByRole('button', { name: '가고 있어요', exact: true }).click()
  await pa.getByRole('button', { name: '직접 만났어요' }).click()
  await expect(sc.getByText('처리할 요청이 없습니다.')).toBeVisible()

  await st.getByRole('button', { name: '도착했어요' }).click()
  await expect(st.getByText('잘 도착했어요!')).toBeVisible()
  await expect(pa.getByRole('img', { name: '아이 위치' })).toHaveCount(0)
})

test('연결이 끊기면 실패를 알리고, 다시 보내면 한 건만 접수된다', async ({ browser }) => {
  const st = await enter(browser, 'student', 'student2')
  // 서버는 처리했지만 응답이 사라진 상황
  let lost = 0
  await st.route('**/api/sos', async (r) => { if (lost++ === 0) { await r.fetch(); await r.abort() } else await r.continue() })
  await st.getByRole('button', { name: '도움 요청' }).click()
  await st.getByRole('button', { name: '다쳤어요' }).click()
  await expect(st.getByText('보내지 못했어요.')).toBeVisible()
  await st.getByRole('button', { name: '다시 보내기' }).click()
  await expect(st.getByText('서버 접수')).toBeVisible()
  const s = await st.evaluate(async () => (await fetch('/api/state', { headers: { 'X-Role': 'student' } })).json())
  expect(s.sos.length).toBe(1)
  await st.getByRole('button', { name: /요청 취소/ }).click()
  await expect(st.getByRole('button', { name: '도움 요청' })).toBeVisible()
  await st.context().setOffline(true)
  await expect(st.getByText(/연결 끊김/)).toBeVisible({ timeout: 25_000 })
  await st.context().setOffline(false)
  await expect(st.getByText('서버 연결됨')).toBeVisible({ timeout: 25_000 })
})

test('경로 없음과 학교의 순찰, 모델 계산', async ({ browser }) => {
  test.setTimeout(100_000)
  const st = await enter(browser, 'student', 'student2')
  await st.getByRole('button', { name: '섬 정류장' }).click()
  await expect(st.getByText('걸어서 갈 수 있는 길을 찾지 못했어요.')).toBeVisible()
  const sc = await enter(browser, 'school', 'school2', 1280)
  await sc.getByRole('button', { name: '순찰 계획 만들기' }).click()
  await sc.getByRole('button', { name: '이상 없음' }).first().click()
  await expect(sc.getByText('확인 기록 1건')).toBeVisible()
  await sc.getByText('값을 바꿔 모델 확인').click()
  await sc.getByRole('button', { name: '계산하기' }).click()
  await expect(sc.getByText(/가운데 [1-4]?\d건보다 특이한 조합입니다/)).toBeVisible({ timeout: 60_000 })
})
