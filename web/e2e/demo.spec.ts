import { expect, test } from '@playwright/test'

test('정적 데모: 서버 없이 탭끼리 이어지고 외부로 요청하지 않는다', async ({ context, baseURL }) => {
  const outside: string[] = []
  context.on('request', (r) => { if (!r.url().startsWith(baseURL!) && !r.url().startsWith('data:')) outside.push(r.url()) })
  const [st, sc] = [await context.newPage(), await context.newPage()]
  await st.goto('/#/student')
  await sc.goto('/#/school')
  await st.getByRole('button', { name: '도움 요청' }).click()
  await st.getByRole('button', { name: '불안한 사람이 있어요' }).click()
  await sc.getByRole('button', { name: '확인하고 있어요' }).click()
  await expect(st.getByText(/확인하고 있어요/).first()).toBeVisible()
  await sc.getByRole('button', { name: '통화로 확인했어요' }).click()
  await expect(st.getByRole('button', { name: '도움 요청' })).toBeVisible()
  expect(outside).toEqual([])
})

for (const [name, width] of [['모바일', 360], ['데스크톱', 1280]] as const) {
  test(`${name} 폭에서 모든 화면이 가로로 넘치지 않고 시뮬레이션 표시가 보인다`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    const errors: string[] = []
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
    for (const h of ['', 'student', 'parent', 'school', 'about']) {
      await page.goto(`/#/${h}`)
      await expect(page.getByText(/^시뮬레이션 ·/)).toBeVisible()
      await page.waitForTimeout(300)
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
    }
    expect(errors).toEqual([])
  })
}

test('키보드만으로 도움 요청을 보낼 수 있다', async ({ page }) => {
  await page.goto('/#/student')
  await page.getByRole('button', { name: '도움 요청' }).focus()
  await page.keyboard.press('Enter')
  await page.getByRole('button', { name: '다쳤어요' }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByText('아직 전달되지 않음').first()).toBeVisible()
})
