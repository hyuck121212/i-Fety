import { useEffect, useMemo, useState } from 'react'
import { DemoBackend } from './demo'
import { ApiError, HttpBackend } from './http'
import { Penguin } from './parts'
import type { Backend, Role } from './types'
import { About } from './views/About'
import { ParentView } from './views/Parent'
import { SchoolView } from './views/School'
import { StudentView } from './views/Student'

type Page = Role | 'home' | 'about'
const PAGES = ['student', 'parent', 'school', 'about']
const read = (): Page => { const h = location.hash.slice(2); return PAGES.includes(h) ? (h as Page) : 'home' }
const ROLES: { role: Role; title: string; body: string; accounts: [string, string][] }[] = [
  { role: 'student', title: '학생', body: '길을 비교하고, 귀가를 알리고, 도움을 요청해요.', accounts: [['student1', '펭이'], ['student2', '얼음이']] },
  { role: 'parent', title: '보호자', body: '귀가 상태를 보고 도움 요청에 답해요.', accounts: [['parent1', '펭이 보호자'], ['parent2', '얼음이 보호자']] },
  { role: 'school', title: '학교', body: '요청을 처리하고 가상 순찰을 계획해요.', accounts: [['school1', '펭귄초'], ['school2', '바다초']] },
]

export function App() {
  const api = useMemo<Backend>(() => (import.meta.env.MODE === 'demo' ? new DemoBackend() : new HttpBackend()), [])
  const [page, setPage] = useState<Page>(read)
  useEffect(() => {
    const f = () => { setPage(read()); scrollTo(0, 0) }
    addEventListener('hashchange', f)
    return () => removeEventListener('hashchange', f)
  }, [])
  return (
    <>
      <div className="simbar">시뮬레이션 · 가상의 마을과 가상 인물입니다. 실제 신고나 위치 추적은 하지 않아요.</div>
      {page === 'home' && <Home live={api.live} />}
      {page === 'about' && <About />}
      {page !== 'home' && page !== 'about' && <Gate key={page} api={api} role={page} />}
    </>
  )
}

function Home({ live }: { live: boolean }) {
  return (
    <main className="home">
      <section className="hero">
        <div>
          <h1>아이프티</h1>
          <p>학교에서 집까지, 아이와 보호자와 학교를 잇는 귀가 도우미</p>
        </div>
        <Penguin size={260} alt="손을 흔드는 아이프티 펭귄" />
      </section>
      <nav className="roles" aria-label="역할 선택">
        {ROLES.map((r) => <a key={r.role} href={`#/${r.role}`} className="role"><b>{r.title}</b><span>{r.body}</span></a>)}
      </nav>
      <p className="muted center">
        {live ? '창을 여러 개 열어 역할을 하나씩 맡으면 서로 이어지는 모습을 볼 수 있어요.' : '새 탭에서 다른 역할을 함께 열어 보세요. 기록은 이 브라우저에만 남아요.'}
      </p>
      <p className="center"><a href="#/about">데이터와 한계</a></p>
    </main>
  )
}

function Gate({ api, role }: { api: Backend; role: Role }) {
  const info = ROLES.find((r) => r.role === role)!
  const [ready, setReady] = useState<boolean | null>(null)
  const [login, setLogin] = useState(info.accounts[0][0])
  const [pw, setPw] = useState('penguin-demo')
  const [error, setError] = useState<string | null>(null)
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    let on = true
    document.title = `아이프티 ${info.title}`
    api.resume(role).then((r) => on && setReady(r)).catch((e: Error) => { if (on) { setError(e.message); setReady(false) } })
    return () => { on = false; document.title = '아이프티' }
  }, [api, role, retry, info.title])

  if (ready === null) return <main className="narrow"><p className="muted">불러오는 중</p></main>
  if (!ready) {
    const submit = async (e: React.FormEvent) => {
      e.preventDefault()
      setError(null)
      try { await api.login(role, login, pw); setReady(true) } catch (x) {
        setError(x instanceof ApiError ? x.message : '로그인하지 못했습니다.')
      }
    }
    return (
      <main className="narrow">
        <a href="#/" className="back">처음으로</a>
        <form className="card login" onSubmit={submit}>
          <Penguin size={96} />
          <h1>{info.title} 화면</h1>
          <label>가상 계정
            <select value={login} onChange={(e) => setLogin(e.target.value)}>
              {info.accounts.map(([id, n]) => <option key={id} value={id}>{n} ({id})</option>)}
            </select>
          </label>
          <label>비밀번호 (시연용 공개 값)
            <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="off" />
          </label>
          {error && <div className="error" role="alert">{error}<button type="button" className="ghost" onClick={() => { setError(null); setReady(null); setRetry((n) => n + 1) }}>다시 연결</button></div>}
          <button className="primary">들어가기</button>
        </form>
      </main>
    )
  }
  const leave = async () => { await api.logout().catch(() => undefined); if (api.live) setReady(false); else location.hash = '#/' }
  const V = { student: StudentView, parent: ParentView, school: SchoolView }[role]
  return <V api={api} leave={leave} />
}
