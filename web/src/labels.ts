import type { Reason, Reply, Resolution, PatrolNote } from './types'

export const REASON: Record<Reason, string> = { lost: '길을 모르겠어요', uneasy: '불안한 사람이 있어요', hurt: '다쳤어요', other: '다른 일이에요' }
export const REPLY: Record<Reply, string> = { coming: '가고 있어요', calling: '전화할게요', checking: '확인하고 있어요' }
export const RESOLUTION: Record<Resolution, string> = { met: '직접 만났어요', called: '통화로 확인했어요', false_alarm: '잘못 누른 요청이에요' }
export const NOTE: Record<PatrolNote, string> = { clear: '이상 없음', obstacle: '적재물 확인', traffic: '차량 많음' }
export const EVENT: Record<string, string> = {
  trip_started: '귀가를 시작했어요', checkin: '잘 가고 있다고 알렸어요', trip_arrived: '도착했어요', trip_cancelled: '귀가를 취소했어요',
  share_on: '위치 공유를 켰어요', share_off: '위치 공유를 껐어요', sos_sent: '도움을 요청했어요', sos_cancelled: '도움 요청을 취소했어요',
  sos_acked: '도움 요청을 확인했어요', sos_resolved: '도움 요청을 마무리했어요', guardian_linked: '보호자가 연결됐어요',
}
export const WHO = { student: '학생', parent: '보호자', school: '학교' } as const
export const detail = (d: string | null) =>
  d === null ? '' : ({ ...REASON, ...REPLY, ...RESOLUTION } as Record<string, string>)[d] ?? d
export const clock = (t: number) => new Date(t * 1000).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' })
export const ago = (t: number, now: number) => {
  const s = Math.max(0, now - t)
  return s < 60 ? '방금' : s < 3600 ? `${Math.floor(s / 60)}분 전` : `${Math.floor(s / 3600)}시간 전`
}
