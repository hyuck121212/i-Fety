import type { Edge, Weights } from './town'
import type { Route, RouteKind } from './types'

/** ml/ifety_ml/routing.py 와 같은 비용 함수·선택 규칙. 두 구현의 일치는 routing.test.ts 가 확인한다. */
export class NoRoute extends Error {}
type Nodes = Record<string, [number, number]>

export const cost = (e: Edge, w: Weights) => e.len * (1 + (e.risk === null ? w.b : w.a * e.risk)) + (e.crossing ? w.c : 0)

export function search(nodes: Nodes, edges: Edge[], s: string, t: string, w: Weights): Edge[] {
  const dist = new Map([[s, 0]])
  const prev = new Map<string, [string, Edge]>()
  const open = new Set(Object.keys(nodes))
  while (open.size) {
    let u: string | null = null
    for (const n of open) if (dist.has(n) && (u === null || dist.get(n)! < dist.get(u)!)) u = n
    if (u === null) throw new NoRoute()
    if (u === t) break
    open.delete(u)
    for (const e of edges) {
      if (!e.walkable || (e.a !== u && e.b !== u)) continue
      const v = e.a === u ? e.b : e.a
      const d = dist.get(u)! + cost(e, w)
      if (open.has(v) && d < (dist.get(v) ?? Infinity)) {
        dist.set(v, d)
        prev.set(v, [u, e])
      }
    }
  }
  const out: Edge[] = []
  for (let n = t; n !== s; ) {
    const [u, e] = prev.get(n)!
    out.unshift(e)
    n = u
  }
  return out
}

function summary(path: Edge[], s: string, kind: RouteKind): Route {
  const nodes = [s]
  for (const e of path) nodes.push(e.a === nodes[nodes.length - 1] ? e.b : e.a)
  const L = path.reduce((x, e) => x + e.len, 0)
  const known = path.filter((e) => e.risk !== null)
  const kl = known.reduce((x, e) => x + e.len, 0)
  const ex = known.reduce((x, e) => x + e.len * e.risk!, 0)
  return {
    kind, nodes, edges: path.map((e) => e.id), length_m: Math.round(L), crossings: path.filter((e) => e.crossing).length,
    exposure: Math.round(ex * 10) / 10, mean_risk: kl ? Math.round((ex / kl) * 1000) / 1000 : null, unknown_ratio: L ? Math.round((1 - kl / L) * 1000) / 1000 : 0,
  }
}

export function options(nodes: Nodes, edges: Edge[], s: string, t: string, ref: Weights): Route[] {
  const base = search(nodes, edges, s, t, { a: 0, b: 0, c: 0 })
  const out = [summary(base, s, 'shortest')]
  for (let a = ref.a; a > 0.05; a /= 2) {
    const r = summary(search(nodes, edges, s, t, { ...ref, a }), s, 'reference')
    if (r.length_m <= out[0].length_m * (ref.max_detour ?? 1.35) + 1) {
      if (r.edges.join() !== out[0].edges.join()) out.push(r)
      break
    }
  }
  return out
}
