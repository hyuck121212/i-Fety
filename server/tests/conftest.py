import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, main  # noqa: E402


class Actor:
    def __init__(self, client, role, csrf):
        self.c, self.h = client, {"X-Role": role, "X-CSRF": csrf}

    def __call__(self, method, path, **kw):
        return self.c.request(method, "/api" + path, headers=self.h, **kw)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("IFETY_DB", str(tmp_path / "t.sqlite"))
    main.hits.clear()
    with TestClient(main.app):
        def login(name):
            c = TestClient(main.app)  # 계정마다 다른 브라우저에 해당하는 별도 쿠키 저장소
            role = name.rstrip("0123456789")
            r = c.post("/api/login", json={"login": name, "password": db.DEMO_PASSWORD, "role": role})
            assert r.status_code == 200, r.text
            return Actor(c, role, r.json()["csrf"])
        yield login
