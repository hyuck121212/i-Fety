import asyncio
import time

import pytest
from app import db, main
from fastapi.testclient import TestClient

from test_flow import sos, start


def test_parent_cannot_reach_unlinked_child(env):
    st, other = env("student1"), env("parent2")
    i = sos(st).json()["id"]
    assert other("GET", "/state").json()["children"] == []
    assert other("POST", f"/sos/{i}/ack", json={}).status_code == 404
    assert other("POST", f"/sos/{i}/resolve", json={"resolution": "met"}).status_code == 404


def test_other_school_and_other_student_are_blocked(env):
    st = env("student1")
    i = sos(st).json()["id"]
    assert env("school2")("GET", "/state").json()["sos"] == []
    assert env("school2")("POST", f"/sos/{i}/ack", json={}).status_code == 404
    assert env("student2")("POST", f"/sos/{i}/cancel").status_code == 404


def test_school_never_sees_trips(env):
    st = env("student1")
    start(st)
    st("PUT", "/share", json={"minutes": 15, "consent": True})
    s = env("school1")("GET", "/state").json()
    assert set(s) == {"now", "simulation", "name", "sos", "patrols"}


@pytest.mark.parametrize("who,method,path,body", [
    ("student1", "POST", "/patrols", {"edges": ["e1"]}), ("parent1", "POST", "/sos", {"key": "abcdefgh1", "reason": "lost"}),
    ("school1", "POST", "/trips", {"destination": "home", "route_kind": "shortest"}), ("student1", "POST", "/links", {"code": "ABCDEFGH"}),
    ("parent1", "POST", "/link-code", None), ("student1", "POST", "/sos/1/ack", {}), ("parent1", "POST", "/analysis/score", {"counts": {}}),
    ("school1", "DELETE", "/my-history", None)])
def test_cross_role_calls_are_forbidden(env, who, method, path, body):
    assert env(who)(method, path, json=body).status_code == 403


def test_role_header_cannot_borrow_another_role(env):
    st = env("student1")
    st.h["X-Role"] = "school"
    assert st("GET", "/state").status_code == 401


def test_csrf_and_session_rules(env):
    st = env("student1")
    good = st.h["X-CSRF"]
    st.h["X-CSRF"] = "x"
    assert sos(st).status_code == 403
    st.h["X-CSRF"] = good
    assert st("POST", "/logout").status_code == 200
    assert st("GET", "/state").status_code == 401
    st = env("student1")
    with db.tx() as c:
        c.execute("UPDATE auth_sessions SET expires_at=?", (time.time() - 1,))
    assert st("GET", "/state").status_code == 401


def test_link_code_single_use_expiry_and_unlink(env):
    st, pa = env("student2"), env("parent2")
    code = st("POST", "/link-code").json()["code"]
    assert pa("POST", "/links", json={"code": code}).status_code == 201
    kid = pa("GET", "/state").json()["children"][0]["id"]
    assert env("parent1")("POST", "/links", json={"code": code}).status_code == 404
    late = st("POST", "/link-code").json()["code"]
    with db.tx() as c:
        c.execute("UPDATE link_codes SET expires_at=?", (time.time() - 1,))
    assert pa("POST", "/links", json={"code": late}).status_code == 404
    i = sos(st).json()["id"]
    assert pa("DELETE", f"/links/{kid}").status_code == 200
    assert pa("POST", f"/sos/{i}/ack", json={}).status_code == 404


def test_guardian_linked_during_open_request_can_ack(env):
    st, pa = env("student2"), env("parent2")
    i = sos(st).json()["id"]
    assert pa("POST", f"/sos/{i}/ack", json={}).status_code == 404
    pa("POST", "/links", json={"code": st("POST", "/link-code").json()["code"]})
    assert pa("GET", "/state").json()["children"][0]["sos"][0]["id"] == i
    assert pa("POST", f"/sos/{i}/ack", json={"reply": "coming"}).status_code == 200


def test_sweep_purges_while_running(env, monkeypatch):
    n = []
    monkeypatch.setattr(db, "purge", lambda: n.append(1))

    async def go():
        t = asyncio.create_task(main.sweep(.01))
        await asyncio.sleep(.3)
        t.cancel()
    asyncio.run(go())
    assert n


def test_rate_limits(env):
    pa = env("parent2")
    assert [pa("POST", "/links", json={"code": "ABCDEFGH"}).status_code for _ in range(6)] == [404] * 5 + [429]
    c = TestClient(main.app)
    r = [c.post("/api/login", json={"login": "student1", "password": "no", "role": "student"}).status_code for _ in range(11)]
    assert r == [401] * 10 + [429]


def test_nothing_secret_is_stored_or_returned(env, tmp_path):
    st = env("student1")
    tok, code = st.c.cookies["ifety_student"], st("POST", "/link-code").json()["code"]
    raw = b"".join(p.read_bytes() for p in tmp_path.glob("t.sqlite*"))
    assert tok.encode() not in raw and code.encode() not in raw and db.DEMO_PASSWORD.encode() not in raw


def test_delete_history_and_retention(env):
    st = env("student1")
    start(st)
    i = sos(st).json()["id"]
    assert st("DELETE", "/my-history").status_code == 409
    st("POST", f"/sos/{i}/cancel")
    assert st("DELETE", "/my-history").status_code == 200
    s = st("GET", "/state").json()
    assert s["trip"] is None and s["events"] == [] and s["sos"] == []
    start(st)
    st("POST", "/trips/current/arrive")
    db.purge(time.time() + 8 * 86400)
    with db.tx() as c:
        assert c.execute("SELECT (SELECT count(*) FROM events)+(SELECT count(*) FROM trips)").fetchone()[0] == 0


def test_bad_input_and_headers(env):
    st = env("student1")
    assert st("POST", "/sos", json={"key": "a b c d e f", "reason": "lost"}).status_code == 422
    assert st("POST", "/sos", json={"key": "abcdefgh1", "reason": "<script>"}).status_code == 422
    r = st("GET", "/state")
    assert "geolocation=()" in r.headers["permissions-policy"] and r.headers["cache-control"] == "no-store"
