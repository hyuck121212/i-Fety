"""i-Fety 시연 서버. 가상 계정·가상 마을만 다루며 외부로 어떤 알림도 보내지 않는다."""
from __future__ import annotations

import asyncio
import json
import secrets
import sys
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml"))
from ifety_ml.routing import Graph, NoRoute  # noqa: E402

TOWN = json.loads((ROOT / "web/src/data/town.json").read_text("utf-8"))
G = Graph({k: tuple(v) for k, v in TOWN["nodes"].items()}, TOWN["edges"])
EDGES = {e["id"] for e in TOWN["edges"]}
SESSION_S, CODE_S, STALE_S = 8 * 3600, 600, 120
REASONS = Literal["lost", "uneasy", "hurt", "other"]
Role = Literal["student", "parent", "school"]


class Hub:
    """사용자별 변경 신호. 내용은 싣지 않고 '다시 읽어라'만 보내 권한 검사를 한 곳에 둔다."""

    def __init__(self):
        self.q: dict[int, set[asyncio.Queue]] = defaultdict(set)

    def notify(self, uids):
        for u in uids:
            for q in self.q.get(u, ()):
                if q.empty():
                    q.put_nowait(1)


hub = Hub()
hits: dict[str, deque] = defaultdict(deque)


def limit(key: str, n: int, per: float) -> None:
    now, d = time.monotonic(), hits[key]
    while d and d[0] < now - per:
        d.popleft()
    if len(d) >= n:
        raise HTTPException(429, "요청이 너무 잦습니다. 잠시 뒤 다시 시도하세요.")
    d.append(now)


async def sweep(every: float = 3600) -> None:
    """서버를 계속 켜 두어도 보유 기간이 지난 기록이 지워지게 한다."""
    while True:
        await asyncio.sleep(every)
        await asyncio.to_thread(db.purge)


@asynccontextmanager
async def life(_):
    db.migrate()
    db.seed()
    db.purge()
    threading.Thread(target=risk_model, daemon=True).start()  # 첫 계산 요청이 모델 로딩을 기다리지 않게
    t = asyncio.create_task(sweep())
    yield
    t.cancel()


app = FastAPI(title="i-Fety demo", lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(req: Request, nxt):
    r = await nxt(req)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    r.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    if req.url.path.startswith("/api"):
        r.headers["Cache-Control"] = "no-store"
    return r


def auth(req: Request, role: str) -> dict:
    tok = req.cookies.get(f"ifety_{role}")
    if tok:
        c = db.connect()
        r = c.execute("""SELECT u.id,u.role,u.name,u.school_id,s.csrf FROM auth_sessions s JOIN users u ON u.id=s.user_id
                         WHERE s.token_hash=? AND s.expires_at>? AND u.role=?""", (db.sha(tok), time.time(), role)).fetchone()
        c.close()
        if r:
            return dict(r)
    raise HTTPException(401, "로그인이 필요합니다.")


def me(req: Request, x_role: Annotated[Role, Header()], x_csrf: Annotated[str, Header()] = "") -> dict:
    u = auth(req, x_role)
    if req.method != "GET" and not secrets.compare_digest(x_csrf.encode(), u["csrf"].encode()):
        raise HTTPException(403, "요청 확인값이 맞지 않습니다.")
    return u


def need(role: str):
    def f(u: Annotated[dict, Depends(me)]) -> dict:
        if u["role"] != role:
            raise HTTPException(403, "이 역할에는 허용되지 않은 기능입니다.")
        return u
    return Depends(f)


Me = Annotated[dict, Depends(me)]
Student, Parent, School = (Annotated[dict, need(r)] for r in ("student", "parent", "school"))


def log(c, sid: int, kind: str, role: str, detail: str | None = None) -> None:
    c.execute("INSERT INTO events(student_id,kind,at,actor_role,detail) VALUES(?,?,?,?,?)", (sid, kind, time.time(), role, detail))


def watchers(c, sid: int, school: bool = True) -> list[int]:
    ids = [r[0] for r in c.execute("SELECT parent_id FROM links WHERE student_id=?", (sid,))]
    if school:
        ids += [r[0] for r in c.execute("""SELECT u.id FROM users u JOIN users s ON s.school_id=u.school_id
                                          WHERE s.id=? AND u.role='school'""", (sid,))]
    return ids


# ---------- 인증 ----------
class Login(BaseModel):
    login: str = Field(max_length=40)
    password: str = Field(max_length=100)
    role: Role


@app.post("/api/login")
def login(b: Login, req: Request, res: Response):
    limit(f"login:{req.client.host if req.client else ''}:{b.login}", 10, 60)
    c = db.connect()
    u = c.execute("SELECT * FROM users WHERE login=?", (b.login,)).fetchone()
    c.close()
    h = db.hash_pw(b.password, u["pw_salt"] if u else b"0" * 16)  # 계정이 없어도 같은 시간을 쓴다
    if not (u and u["role"] == b.role and secrets.compare_digest(h, u["pw_hash"])):
        raise HTTPException(401, "아이디 또는 비밀번호가 맞지 않습니다.")
    tok, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(18)
    with db.tx() as c:
        c.execute("INSERT INTO auth_sessions VALUES(?,?,?,?)", (db.sha(tok), u["id"], csrf, time.time() + SESSION_S))
    res.set_cookie(f"ifety_{b.role}", tok, max_age=SESSION_S, httponly=True, samesite="strict", secure=req.url.scheme == "https")
    return {"csrf": csrf, "name": u["name"], "role": u["role"]}


@app.get("/api/session")
def session(u: Me):
    return {"csrf": u["csrf"], "name": u["name"], "role": u["role"]}


@app.post("/api/logout")
def logout(u: Me, req: Request, res: Response):
    with db.tx() as c:
        c.execute("DELETE FROM auth_sessions WHERE token_hash=?", (db.sha(req.cookies[f"ifety_{u['role']}"]),))
    res.delete_cookie(f"ifety_{u['role']}")
    return {"ok": True}


# ---------- 상태 조회 ----------
def sos_rows(c, where: str, args) -> list[dict]:
    out = []
    for s in c.execute(f"SELECT s.*,u.name student FROM sos s JOIN users u ON u.id=s.student_id WHERE {where} ORDER BY s.id DESC LIMIT 20", args).fetchall():
        rc = c.execute("""SELECT u.role,u.name,r.delivered_at,r.acked_at,r.reply FROM receipts r JOIN users u ON u.id=r.user_id
                          WHERE r.sos_id=? ORDER BY u.role,u.id""", (s["id"],)).fetchall()
        out.append({k: s[k] for k in ("id", "student", "reason", "status", "created_at", "closed_at", "resolution")} | {"receipts": [dict(r) for r in rc]})
    return out


def trip_of(c, sid: int, with_place: bool) -> dict | None:
    t = c.execute("SELECT * FROM trips WHERE student_id=? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
    if not t:
        return None
    keys = ["id", "status", "started_at", "last_checkin_at", "ended_at"] + (["destination", "route_kind", "step"] if with_place else [])
    last = t["last_checkin_at"] or t["started_at"]
    return {k: t[k] for k in keys} | {"stale": t["status"] == "active" and time.time() - last > STALE_S}


def share_of(c, sid: int) -> float | None:
    r = c.execute("SELECT expires_at FROM shares WHERE student_id=? AND expires_at>?", (sid, time.time())).fetchone()
    return r[0] if r else None


def events_of(c, sid: int, n: int = 30) -> list[dict]:
    return [dict(r) for r in c.execute("SELECT id,kind,at,actor_role,detail FROM events WHERE student_id=? ORDER BY id DESC LIMIT ?", (sid, n))]


@app.get("/api/state")
def state(u: Me):
    """역할별로 볼 수 있는 것만 돌려준다. 보호자·학교가 읽는 순간이 '전달됨' 시각이 된다."""
    now = time.time()
    if u["role"] != "student":
        with db.tx() as c:
            new = [r[0] for r in c.execute("""SELECT s.student_id FROM receipts r JOIN sos s ON s.id=r.sos_id
                                              WHERE r.user_id=? AND r.delivered_at IS NULL""", (u["id"],))]
            c.execute("UPDATE receipts SET delivered_at=? WHERE user_id=? AND delivered_at IS NULL", (now, u["id"]))
        hub_notify(new)
    c = db.connect()
    try:
        if u["role"] == "student":
            body = {"trip": trip_of(c, u["id"], True), "share_until": share_of(c, u["id"]), "events": events_of(c, u["id"]),
                    "sos": sos_rows(c, "s.student_id=?", (u["id"],)),
                    "guardians": [r[0] for r in c.execute("SELECT name FROM users JOIN links ON parent_id=id WHERE student_id=?", (u["id"],))]}
        elif u["role"] == "parent":
            kids = c.execute("SELECT id,name FROM users JOIN links ON student_id=id WHERE parent_id=? ORDER BY id", (u["id"],)).fetchall()
            body = {"children": [{"id": k["id"], "name": k["name"], "share_until": share_of(c, k["id"]),
                                  "trip": trip_of(c, k["id"], share_of(c, k["id"]) is not None), "events": events_of(c, k["id"]),
                                  "sos": sos_rows(c, "s.student_id=?", (k["id"],))} for k in kids]}
        else:
            # 학교에는 개별 귀가 기록이나 위치를 주지 않는다. 도움 요청과 가상 순찰만 보인다.
            body = {"sos": sos_rows(c, "u.school_id=?", (u["school_id"],)),
                    "patrols": [dict(r) for r in c.execute("SELECT id,edge_id,status,note,created_at,done_at FROM patrols WHERE school_id=? ORDER BY id DESC LIMIT 30", (u["school_id"],))]}
    finally:
        c.close()
    return {"now": now, "simulation": True, "name": u["name"], **body}


loop: asyncio.AbstractEventLoop | None = None


def hub_notify(uids) -> None:
    if loop and uids:
        loop.call_soon_threadsafe(hub.notify, list(uids))


@app.get("/api/stream")
async def stream(req: Request, role: Annotated[Role, Query()]):
    global loop
    u = await asyncio.to_thread(auth, req, role)
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    hub.q[u["id"]].add(q)

    async def gen():
        try:
            yield "event: hello\ndata: 1\n\n"
            while not await req.is_disconnected():
                try:
                    await asyncio.wait_for(q.get(), 15)
                    yield "event: changed\ndata: 1\n\n"
                except asyncio.TimeoutError:
                    await asyncio.to_thread(auth, req, role)  # 로그아웃·만료된 세션이면 스트림을 끝낸다
                    yield "event: ping\ndata: 1\n\n"
        except HTTPException:
            return
        finally:
            hub.q[u["id"]].discard(q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


# ---------- 학생 ----------
def find_routes(dest: str, blocked: frozenset = frozenset()) -> list[dict]:
    if dest not in TOWN["places"] or dest == "school":
        raise HTTPException(422, "선택할 수 없는 목적지입니다.")
    try:
        return G.options(TOWN["places"]["school"]["node"], TOWN["places"][dest]["node"], blocked)
    except NoRoute:
        raise HTTPException(409, "이어진 보행 경로가 없습니다.") from None


@app.get("/api/routes")
def routes(u: Student, dest: Annotated[str, Query(max_length=20)], blocked: Annotated[str, Query(max_length=200)] = ""):
    b = frozenset(filter(None, blocked.split(",")))
    if b - EDGES:
        raise HTTPException(422, "지도에 없는 구간입니다.")
    return {"dest": dest, "options": find_routes(dest, b)}


class TripIn(BaseModel):
    destination: str = Field(max_length=20)
    route_kind: Literal["shortest", "reference"]


@app.post("/api/trips", status_code=201)
def start(b: TripIn, u: Student):
    find_routes(b.destination)
    with db.tx() as c:
        if c.execute("SELECT 1 FROM trips WHERE student_id=? AND status='active'", (u["id"],)).fetchone():
            raise HTTPException(409, "이미 귀가 중입니다.")
        c.execute("INSERT INTO trips(student_id,destination,route_kind,status,started_at) VALUES(?,?,?,'active',?)",
                  (u["id"], b.destination, b.route_kind, time.time()))
        log(c, u["id"], "trip_started", "student")
        w = watchers(c, u["id"], school=False)
    hub_notify([u["id"], *w])
    return {"ok": True}


@app.post("/api/trips/current/{action}")
def trip_action(action: Literal["checkin", "arrive", "cancel"], u: Student):
    now = time.time()
    with db.tx() as c:
        t = c.execute("SELECT * FROM trips WHERE student_id=? AND status='active'", (u["id"],)).fetchone()
        if not t:
            raise HTTPException(409, "진행 중인 귀가가 없습니다.")
        if action == "checkin":
            n = next((o for o in find_routes(t["destination"]) if o["kind"] == t["route_kind"]), find_routes(t["destination"])[0])["nodes"]
            c.execute("UPDATE trips SET last_checkin_at=?, step=min(step+1,?) WHERE id=?", (now, len(n) - 1, t["id"]))
        else:
            c.execute("UPDATE trips SET status=?, ended_at=? WHERE id=?", ("arrived" if action == "arrive" else "cancelled", now, t["id"]))
            c.execute("DELETE FROM shares WHERE student_id=?", (u["id"],))  # 귀가가 끝나면 위치 공유도 끝난다
        log(c, u["id"], {"checkin": "checkin", "arrive": "trip_arrived", "cancel": "trip_cancelled"}[action], "student")
        w = watchers(c, u["id"], school=False)
    hub_notify([u["id"], *w])
    return {"ok": True}


class ShareIn(BaseModel):
    minutes: Literal[15, 30, 60]
    consent: Literal[True]


@app.put("/api/share")
def share(b: ShareIn, u: Student):
    now = time.time()
    with db.tx() as c:
        if not c.execute("SELECT 1 FROM trips WHERE student_id=? AND status='active'", (u["id"],)).fetchone():
            raise HTTPException(409, "귀가 중에만 공유할 수 있습니다.")
        c.execute("INSERT OR REPLACE INTO shares VALUES(?,?,?)", (u["id"], now, now + b.minutes * 60))
        log(c, u["id"], "share_on", "student", f"{b.minutes}분")
        w = watchers(c, u["id"], school=False)
    hub_notify([u["id"], *w])
    return {"ok": True}


@app.delete("/api/share")
def unshare(u: Student):
    with db.tx() as c:
        if c.execute("DELETE FROM shares WHERE student_id=?", (u["id"],)).rowcount:
            log(c, u["id"], "share_off", "student")
        w = watchers(c, u["id"], school=False)
    hub_notify([u["id"], *w])
    return {"ok": True}


class SosIn(BaseModel):
    key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")
    reason: REASONS


@app.post("/api/sos", status_code=201)
def sos(b: SosIn, u: Student):
    """같은 key 로 다시 보내면 새로 만들지 않고 기존 접수를 돌려준다(연결이 끊겨 재시도할 때)."""
    with db.tx() as c:
        old = c.execute("SELECT id FROM sos WHERE student_id=? AND (idem_key=? OR status IN('open','acknowledged'))", (u["id"], b.key)).fetchone()
        if old:
            return {"id": old[0], "duplicate": True}
        limit(f"sos:{u['id']}", 6, 60)
        w = watchers(c, u["id"])
        i = c.execute("INSERT INTO sos(student_id,idem_key,reason,status,created_at) VALUES(?,?,?,'open',?)",
                      (u["id"], b.key, b.reason, time.time())).lastrowid
        c.executemany("INSERT INTO receipts(sos_id,user_id) VALUES(?,?)", [(i, x) for x in w])
        log(c, u["id"], "sos_sent", "student", b.reason)
    hub_notify([u["id"], *w])
    return {"id": i, "duplicate": False}


@app.post("/api/sos/{sid}/cancel")
def sos_cancel(sid: int, u: Student):
    with db.tx() as c:
        n = c.execute("UPDATE sos SET status='cancelled', closed_at=? WHERE id=? AND student_id=? AND status IN('open','acknowledged')",
                      (time.time(), sid, u["id"])).rowcount
        if not n:
            raise HTTPException(404, "취소할 수 있는 요청이 없습니다.")
        log(c, u["id"], "sos_cancelled", "student")
        w = watchers(c, u["id"])
    hub_notify([u["id"], *w])
    return {"ok": True}


@app.post("/api/link-code")
def link_code(u: Student):
    limit(f"code:{u['id']}", 5, 600)
    code = "".join(secrets.choice("23456789ABCDEFGHJKMNPQRSTUVWXYZ") for _ in range(8))
    with db.tx() as c:
        c.execute("DELETE FROM link_codes WHERE student_id=? AND used_at IS NULL", (u["id"],))
        c.execute("INSERT INTO link_codes(code_hash,student_id,expires_at) VALUES(?,?,?)", (db.sha(code), u["id"], time.time() + CODE_S))
    return {"code": code, "expires_in": CODE_S}


@app.delete("/api/my-history")
def erase(u: Student):
    with db.tx() as c:
        if c.execute("SELECT 1 FROM sos WHERE student_id=? AND status IN('open','acknowledged')", (u["id"],)).fetchone():
            raise HTTPException(409, "처리 중인 도움 요청이 있어 지울 수 없습니다.")
        for t in ("events", "sos", "trips", "shares"):
            c.execute(f"DELETE FROM {t} WHERE student_id=?", (u["id"],))
        w = watchers(c, u["id"])
    hub_notify([u["id"], *w])
    return {"ok": True}


# ---------- 보호자 ----------
class CodeIn(BaseModel):
    code: str = Field(min_length=8, max_length=8)


@app.post("/api/links", status_code=201)
def link(b: CodeIn, u: Parent):
    limit(f"link:{u['id']}", 5, 600)
    with db.tx() as c:
        r = c.execute("SELECT student_id FROM link_codes WHERE code_hash=? AND used_at IS NULL AND expires_at>?",
                      (db.sha(b.code.upper()), time.time())).fetchone()
        if not r:
            raise HTTPException(404, "코드가 틀렸거나 만료되었습니다.")
        c.execute("UPDATE link_codes SET used_at=? WHERE code_hash=?", (time.time(), db.sha(b.code.upper())))
        c.execute("INSERT OR IGNORE INTO links VALUES(?,?,?)", (u["id"], r[0], time.time()))
        # 연결하기 전에 보낸 요청도 진행 중이면 확인할 수 있게 받는 사람에 넣는다
        c.execute("""INSERT OR IGNORE INTO receipts(sos_id,user_id) SELECT id,? FROM sos
                     WHERE student_id=? AND status IN('open','acknowledged')""", (u["id"], r[0]))
        log(c, r[0], "guardian_linked", "parent")
    hub_notify([u["id"], r[0]])
    return {"ok": True}


@app.delete("/api/links/{student_id}")
def unlink(student_id: int, u: Parent):
    with db.tx() as c:
        if not c.execute("DELETE FROM links WHERE parent_id=? AND student_id=?", (u["id"], student_id)).rowcount:
            raise HTTPException(404, "연결된 자녀가 아닙니다.")
        c.execute("""DELETE FROM receipts WHERE user_id=? AND sos_id IN(SELECT id FROM sos WHERE student_id=?)""", (u["id"], student_id))
    hub_notify([u["id"], student_id])
    return {"ok": True}


# ---------- 보호자·학교 공통: 도움 요청 확인 ----------
class AckIn(BaseModel):
    reply: Literal["coming", "calling", "checking"] | None = None


def sos_for(c, sid: int, u: dict):
    """수신자로 지정된 사람만 접근한다. 남의 요청은 존재 여부도 알려주지 않는다."""
    s = c.execute("SELECT s.* FROM sos s JOIN receipts r ON r.sos_id=s.id WHERE s.id=? AND r.user_id=?", (sid, u["id"])).fetchone()
    if not s:
        raise HTTPException(404, "도움 요청을 찾을 수 없습니다.")
    return s


@app.post("/api/sos/{sid}/ack")
def ack(sid: int, b: AckIn, u: Me):
    if u["role"] == "student":
        raise HTTPException(403, "보호자와 학교만 확인할 수 있습니다.")
    now = time.time()
    with db.tx() as c:
        s = sos_for(c, sid, u)
        if s["status"] in ("resolved", "cancelled"):
            raise HTTPException(409, "이미 끝난 요청입니다.")
        c.execute("""UPDATE receipts SET delivered_at=coalesce(delivered_at,?), acked_at=coalesce(acked_at,?), reply=coalesce(?,reply)
                     WHERE sos_id=? AND user_id=?""", (now, now, b.reply, sid, u["id"]))
        c.execute("UPDATE sos SET status='acknowledged' WHERE id=? AND status='open'", (sid,))
        log(c, s["student_id"], "sos_acked", u["role"], b.reply)
        w = watchers(c, s["student_id"])
    hub_notify([s["student_id"], *w])
    return {"ok": True}


class CloseIn(BaseModel):
    resolution: Literal["met", "called", "false_alarm"]


@app.post("/api/sos/{sid}/resolve")
def resolve(sid: int, b: CloseIn, u: Me):
    if u["role"] == "student":
        raise HTTPException(403, "보호자와 학교만 처리할 수 있습니다.")
    with db.tx() as c:
        s = sos_for(c, sid, u)
        if s["status"] != "acknowledged":
            raise HTTPException(409, "먼저 확인한 요청만 종결할 수 있습니다." if s["status"] == "open" else "이미 끝난 요청입니다.")
        c.execute("UPDATE sos SET status='resolved', closed_at=?, resolution=? WHERE id=?", (time.time(), b.resolution, sid))
        log(c, s["student_id"], "sos_resolved", u["role"], b.resolution)
        w = watchers(c, s["student_id"])
    hub_notify([s["student_id"], *w])
    return {"ok": True}


# ---------- 학교 ----------
class PatrolIn(BaseModel):
    edges: list[str] = Field(min_length=1, max_length=12)


@app.post("/api/patrols", status_code=201)
def patrol(b: PatrolIn, u: School):
    if set(b.edges) - EDGES or len(set(b.edges)) != len(b.edges):
        raise HTTPException(422, "가상 마을에 없는 구간이거나 중복입니다.")
    with db.tx() as c:
        c.execute("DELETE FROM patrols WHERE school_id=? AND status='planned'", (u["school_id"],))
        c.executemany("INSERT INTO patrols(school_id,edge_id,status,created_at) VALUES(?,?,'planned',?)",
                      [(u["school_id"], e, time.time()) for e in b.edges])
    hub_notify([u["id"]])
    return {"ok": True}


class DoneIn(BaseModel):
    note: Literal["clear", "obstacle", "traffic"]


@app.post("/api/patrols/{pid}/done")
def patrol_done(pid: int, b: DoneIn, u: School):
    with db.tx() as c:
        if not c.execute("UPDATE patrols SET status='done', note=?, done_at=? WHERE id=? AND school_id=? AND status='planned'",
                         (b.note, time.time(), pid, u["school_id"])).rowcount:
            raise HTTPException(404, "확인할 순찰 항목이 없습니다.")
    hub_notify([u["id"]])
    return {"ok": True}


class ScoreIn(BaseModel):
    counts: dict[str, Annotated[float, Field(ge=0, le=100)]] = Field(max_length=10)


_risk: dict | None = None
_risk_lock = threading.Lock()


def risk_model() -> dict:
    global _risk
    with _risk_lock:
        if _risk is None:
            import joblib
            _risk = joblib.load(ROOT / "artifacts/public/risk_demo.joblib")
        return _risk


@app.post("/api/analysis/score")
def score(b: ScoreIn, u: School):
    """가상 관측으로 학습한 공개용 모델로 입력 조합이 얼마나 특이한지 계산한다."""
    import numpy as np
    m = risk_model()
    f = m["features"]
    if set(b.counts) - set(f):
        raise HTTPException(422, "알 수 없는 항목입니다.")
    from ifety_ml.town import explain
    # 관측은 정수뿐이라 평균(소수)을 그대로 넣으면 무엇이든 특이하게 나온다
    x = np.array([b.counts.get(k, float(round(v))) for k, v in zip(f, m["typical"])])
    s = float(np.searchsorted(m["ref"], m["det"].score(x[None])[0]) / len(m["ref"]))
    return {"index": round(s, 3), "why": explain(m["det"], x, m["median"], m["typical"]), "trained_on": "가상 관측"}


@app.get("/api/health")
def health():
    c = db.connect()
    c.execute("SELECT 1")
    c.close()
    return {"ok": True, "simulation": True}


@app.api_route("/api/{_:path}", methods=["GET", "POST", "PUT", "DELETE"])
def missing(_: str):
    raise HTTPException(404, "없는 주소입니다.")


DIST = ROOT / "web/dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{p:path}")
    def spa(p: str):
        f = (DIST / p).resolve()
        return FileResponse(f if p and f.is_file() and f.is_relative_to(DIST) else DIST / "index.html")
