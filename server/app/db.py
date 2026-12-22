"""SQLite 연결, 순차 마이그레이션, 가상 계정 시드, 보존 기간 정리."""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
RETENTION_DAYS = 7
DEMO_PASSWORD = "penguin-demo"  # 가상 계정 전용 공개 샘플 값
DEMO_USERS = [("student1", "student", "펭이", 1), ("student2", "student", "얼음이", 1), ("parent1", "parent", "펭이 보호자", 1),
              ("parent2", "parent", "얼음이 보호자", 1), ("school1", "school", "펭귄초 안전담당", 1), ("school2", "school", "바다초 안전담당", 2)]


def db_path() -> Path:
    return Path(os.environ.get("IFETY_DB", HERE.parent / "var" / "demo.sqlite"))


def connect() -> sqlite3.Connection:
    p = db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p, timeout=5, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    return c


@contextmanager
def tx():
    """쓰기 트랜잭션. 동시에 들어온 요청이 같은 상태를 두 번 바꾸지 못하게 IMMEDIATE 로 잠근다."""
    c = connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.execute("COMMIT")
    except BaseException:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    finally:
        c.close()


def hash_pw(pw: str, salt: bytes) -> bytes:
    return hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def migrate() -> None:
    c = connect()
    v = c.execute("PRAGMA user_version").fetchone()[0]
    for f in sorted((HERE / "migrations").glob("*.sql")):
        n = int(f.name[:3])
        if n > v:
            c.executescript(f"BEGIN;{f.read_text('utf-8')};PRAGMA user_version={n};COMMIT;")
    c.close()


def seed() -> None:
    with tx() as c:
        if c.execute("SELECT count(*) FROM users").fetchone()[0]:
            return
        for login, role, name, school in DEMO_USERS:
            salt = secrets.token_bytes(16)
            c.execute("INSERT INTO users(login,role,name,school_id,pw_salt,pw_hash) VALUES(?,?,?,?,?,?)",
                      (login, role, name, school, salt, hash_pw(DEMO_PASSWORD, salt)))
        c.execute("""INSERT INTO links SELECT p.id, s.id, ? FROM users p, users s
                     WHERE (p.login='parent1' AND s.login='student1')""", (time.time(),))


def purge(now: float | None = None) -> None:
    now = now or time.time()
    old = now - RETENTION_DAYS * 86400
    with tx() as c:
        c.execute("DELETE FROM events WHERE at<?", (old,))
        c.execute("DELETE FROM sos WHERE closed_at<?", (old,))
        c.execute("DELETE FROM trips WHERE ended_at<?", (old,))
        c.execute("DELETE FROM patrols WHERE created_at<?", (old,))
        c.execute("DELETE FROM auth_sessions WHERE expires_at<?", (now,))
        c.execute("DELETE FROM link_codes WHERE expires_at<?", (now,))
        c.execute("DELETE FROM shares WHERE expires_at<?", (now,))
