// README 화면 갱신: 서버를 켠 뒤 `node scripts/shots.mjs http://127.0.0.1:8020 ../docs/images`
import { chromium } from '@playwright/test'

const [base, out] = process.argv.slice(2)
const b = await chromium.launch({ channel: process.env.PW_CHANNEL ?? 'msedge' })
const open = async (role, width, height) => {
  const p = await (await b.newContext({ viewport: { width, height }, locale: 'ko-KR', reducedMotion: 'reduce' })).newPage()
  await p.goto(`${base}/#/${role}`)
  if (['student', 'parent', 'school'].includes(role)) {
    await p.getByRole('button', { name: '들어가기' }).click()
    await p.getByText('서버 연결됨').waitFor()
  }
  return p
}
const shot = async (p, n, fullPage = false) => { await p.waitForTimeout(500); await p.screenshot({ path: `${out}/${n}.png`, fullPage }) }
await shot(await open('', 1100, 640), 'home')
const st = await open('student', 390, 844)
const pa = await open('parent', 390, 844)
const sc = await open('school', 1280, 900)
await st.getByRole('button', { name: '우리 집' }).click()
await st.getByRole('button', { name: '이 길로 출발하기' }).waitFor()
await st.setViewportSize({ width: 390, height: 1130 }) // 고정 버튼이 지도를 가리지 않게
await shot(st, 'student-route')
await st.setViewportSize({ width: 390, height: 844 })
await st.getByRole('button', { name: '이 길로 출발하기' }).click()
await st.getByLabel(/동의/).check()
await st.getByRole('button', { name: '공유 켜기' }).click()
for (let i = 0; i < 3; i++) { await st.getByRole('button', { name: '잘 가고 있어요' }).click(); await st.waitForTimeout(400) }
await st.evaluate(() => scrollTo(0, 0))
await shot(st, 'student-walking')
await shot(pa, 'parent-trip')
await sc.getByRole('button', { name: '순찰 계획 만들기' }).click()
await st.getByRole('button', { name: '도움 요청' }).click()
await shot(st, 'student-sos')
await st.getByRole('button', { name: '길을 모르겠어요' }).click()
await sc.getByRole('button', { name: '확인하고 있어요' }).click()
await shot(st, 'student-status')
await shot(pa, 'parent-alert')
await sc.locator('.hit').nth(20).click({ force: true })
await shot(sc, 'school', true)
await shot(await open('about', 800, 900), 'about', true)
await b.close()
