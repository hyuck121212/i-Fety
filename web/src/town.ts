import raw from './data/town.json'
import type { Why } from './types'

export interface Edge {
  id: string; a: string; b: string; len: number; kind: string; crossing: boolean; walkable: boolean
  risk: number | null; passes: number; mean?: Record<string, number>; why?: Why[]
}
export interface Weights { a: number; b: number; c: number; max_detour?: number }
interface Plan { order: string[]; time_s: number; priority: number }
interface Town {
  name: string; width: number; height: number; nodes: Record<string, [number, number]>; edges: Edge[]
  places: Record<string, { label: string; node: string }>; weights: { reference: Weights; shortest: Weights }
  features: Record<string, string>; typical: Record<string, number>; model: { kind: string; trained_on: string }
  patrol: { budget_s: number; stay_s: number; plans: Record<'greedy' | 'ortools', Plan> }
}
export const town = raw as unknown as Town
export const edgeById = new Map(town.edges.map((e) => [e.id, e]))
export const mid = (id: string): [number, number] => {
  const e = edgeById.get(id)!
  const [p, q] = [town.nodes[e.a], town.nodes[e.b]]
  return [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]
}
export const level = (r: number | null) => (r === null ? 'none' : r < 0.55 ? 'low' : r < 0.65 ? 'mid' : 'high')
export const LEVEL_LABEL = { none: '자료 없음', low: '평소 수준', mid: '조금 특이', high: '많이 특이' } as const
/** 구간을 번호 대신 부를 이름. 가상 마을 안에서만 쓰는 표기다. */
export const edgeName = (id: string) => `${edgeById.get(id)?.kind === 'main' ? '큰길' : '골목'} ${Number(id.slice(1)) + 1}`
