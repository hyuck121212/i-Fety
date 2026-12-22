import { useCallback, useEffect, useRef, useState } from 'react'
import type { Backend, Link } from './types'

/** 상태 구독. 읽기에 실패하면 마지막으로 받은 내용을 남기고 받은 시각을 함께 보여준다. */
export function useLive<T extends { now: number }>(api: Backend) {
  const [data, setData] = useState<T | null>(null)
  const [link, setLink] = useState<Link>('connecting')
  const [syncedAt, setSyncedAt] = useState<number | null>(null)
  const [tick, setTick] = useState(() => Date.now() / 1000)
  const seq = useRef(0)

  const refresh = useCallback(async () => {
    const n = ++seq.current
    try {
      const s = await api.state<T>()
      if (n !== seq.current) return // 늦게 도착한 옛 응답은 버린다
      setData(s)
      setSyncedAt(Date.now() / 1000)
    } catch {
      setLink('offline')
    }
  }, [api])

  useEffect(() => api.subscribe(() => void refresh(), setLink), [api, refresh])
  useEffect(() => {
    const t = setInterval(() => setTick(Date.now() / 1000), 5000)
    return () => clearInterval(t)
  }, [])
  return { data, link, syncedAt, refresh, tick }
}

export function useAction(after: () => Promise<void> | void) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = async (f: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    try {
      await f()
      await after()
      return true
    } catch (e) {
      setError(e instanceof Error ? e.message : '요청을 처리하지 못했습니다.')
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, run }
}
