import time

from app import db


def start(st, dest="home"):
    return st("POST", "/trips", json={"destination": dest, "route_kind": "reference"})


def sos(st, key="key-00000001", reason="lost"):
    return st("POST", "/sos", json={"key": key, "reason": reason})


def test_trip_start_checkin_arrive_is_visible_to_parent(env):
    st, pa = env("student1"), env("parent1")
    assert start(st).status_code == 201
    assert start(st).status_code == 409
    assert pa("GET", "/state").json()["children"][0]["trip"]["status"] == "active"
    assert st("POST", "/trips/current/checkin").status_code == 200
    assert st("POST", "/trips/current/arrive").status_code == 200
    kid = pa("GET", "/state").json()["children"][0]
    assert kid["trip"]["status"] == "arrived"
    assert [e["kind"] for e in kid["events"]] == ["trip_arrived", "checkin", "trip_started"]
    assert st("POST", "/trips/current/checkin").status_code == 409


def test_sos_sent_delivered_acked_resolved_are_separate_states(env):
    st, pa, sc = env("student1"), env("parent1"), env("school1")
    i = sos(st).json()["id"]
    s = st("GET", "/state").json()["sos"][0]
    assert s["status"] == "open" and all(r["delivered_at"] is None for r in s["receipts"]) and len(s["receipts"]) == 2
    pa("GET", "/state")
    got = {r["role"]: r["delivered_at"] for r in st("GET", "/state").json()["sos"][0]["receipts"]}
    assert got["parent"] and got["school"] is None
    assert sc("POST", f"/sos/{i}/resolve", json={"resolution": "met"}).status_code == 409
    assert sc("POST", f"/sos/{i}/ack", json={"reply": "checking"}).status_code == 200
    assert st("GET", "/state").json()["sos"][0]["status"] == "acknowledged"
    assert pa("POST", f"/sos/{i}/resolve", json={"resolution": "called"}).status_code == 200
    s = sc("GET", "/state").json()["sos"][0]
    assert s["status"] == "resolved" and s["resolution"] == "called"
    assert sc("POST", f"/sos/{i}/ack", json={}).status_code == 409


def test_retry_with_same_key_does_not_duplicate(env):
    st = env("student1")
    a, b = sos(st).json(), sos(st).json()
    assert a["id"] == b["id"] and b["duplicate"]
    assert sos(st, "other-key-01").json()["id"] == a["id"]  # 열린 요청이 있으면 하나로 모은다
    assert len(st("GET", "/state").json()["sos"]) == 1


def test_cancel_and_new_request(env):
    st = env("student1")
    i = sos(st).json()["id"]
    assert st("POST", f"/sos/{i}/cancel").status_code == 200
    assert st("POST", f"/sos/{i}/cancel").status_code == 404
    assert sos(st, "second-key-1").json()["id"] != i


def test_unread_request_waits_until_receiver_connects(env):
    st = env("student1")
    sos(st)
    late = env("school1")  # 요청 뒤에 접속해도 받는다
    assert late("GET", "/state").json()["sos"][0]["status"] == "open"
    r = {x["role"]: x for x in st("GET", "/state").json()["sos"][0]["receipts"]}
    assert r["school"]["delivered_at"] and not r["parent"]["delivered_at"]


def test_share_is_off_by_default_and_ends(env):
    st, pa = env("student1"), env("parent1")
    assert st("PUT", "/share", json={"minutes": 15, "consent": True}).status_code == 409
    start(st)
    trip = pa("GET", "/state").json()["children"][0]["trip"]
    assert "step" not in trip and "destination" not in trip
    assert st("PUT", "/share", json={"minutes": 15, "consent": False}).status_code == 422
    assert st("PUT", "/share", json={"minutes": 15, "consent": True}).status_code == 200
    assert "step" in pa("GET", "/state").json()["children"][0]["trip"]
    with db.tx() as c:
        c.execute("UPDATE shares SET expires_at=?", (time.time() - 1,))
    assert "step" not in pa("GET", "/state").json()["children"][0]["trip"]
    st("PUT", "/share", json={"minutes": 15, "consent": True})
    assert st("DELETE", "/share").status_code == 200
    assert "step" not in pa("GET", "/state").json()["children"][0]["trip"]


def test_routes_and_no_route(env):
    st = env("student1")
    o = st("GET", "/routes?dest=home").json()["options"]
    assert o[0]["kind"] == "shortest" and all(x["length_m"] >= o[0]["length_m"] for x in o)
    assert st("GET", "/routes?dest=island").status_code == 409
    assert start(st, "island").status_code == 409
    assert st("GET", "/routes?dest=mars").status_code == 422
    assert st("GET", "/routes?dest=home&blocked=zzz").status_code == 422
    blocked = o[0]["edges"][1]
    assert blocked not in st("GET", f"/routes?dest=home&blocked={blocked}").json()["options"][0]["edges"]


def test_patrol_plan_and_done(env):
    a, b = env("school1"), env("school2")
    assert a("POST", "/patrols", json={"edges": ["e1", "e2"]}).status_code == 201
    assert a("POST", "/patrols", json={"edges": ["nope"]}).status_code == 422
    p = a("GET", "/state").json()["patrols"]
    assert len(p) == 2 and b("GET", "/state").json()["patrols"] == []
    assert b("POST", f"/patrols/{p[0]['id']}/done", json={"note": "clear"}).status_code == 404
    assert a("POST", f"/patrols/{p[0]['id']}/done", json={"note": "clear"}).status_code == 200


def test_live_scoring_reacts_to_obstacles(env):
    sc = env("school1")
    lo = sc("POST", "/analysis/score", json={"counts": {}}).json()
    hi = sc("POST", "/analysis/score", json={"counts": {"obstacle": 20, "signboard": 6}}).json()
    assert lo["index"] < .5 < hi["index"] and hi["why"][0]["feature"] in ("obstacle", "signboard")
    assert sc("POST", "/analysis/score", json={"counts": {"child": 1}}).status_code == 422
