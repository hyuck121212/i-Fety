import { expect, test } from 'vitest'
import fixture from './routing.fixture.json'
import { NoRoute, options } from './routing'
import { town } from './town'

test('Python 구현과 모든 표본에서 같은 결과를 낸다', () => {
  for (const { a, b, options: want } of fixture) {
    const run = () => options(town.nodes, town.edges, a, b, town.weights.reference)
    if (want === null) expect(run).toThrow(NoRoute)
    else {
      const got = run()
      expect(got.map((r) => [r.kind, r.edges, r.nodes, r.length_m, r.crossings])).toEqual(want.map((r) => [r.kind, r.edges, r.nodes, r.length_m, r.crossings]))
      got.forEach((r, i) => expect(r.exposure).toBeCloseTo(want[i].exposure, 0))
    }
  }
})

test('가상 마을에는 실제 좌표나 실제 학교 이름이 없다', () => {
  const s = JSON.stringify(town)
  expect(s.match(/[가-힣]+초등학교/g)).toEqual(['펭귄초등학교'])
  expect(s).not.toMatch(/대구|3[5-8]\.\d{4}|12[6-9]\.\d{4}/)
})
