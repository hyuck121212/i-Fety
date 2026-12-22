"""공공데이터포털에서 로그인 없이 제공하는 파일데이터를 내려받는다.

포털의 공개 '다운로드' 버튼과 같은 요청만 사용한다. 파일은 data/raw(깃 제외)에 두고
해시·수정일·이용허락범위를 data/raw/manifest.json 에 기록한다. 내려받기에 실패하면 기존
파일을 유지하고 stale=true 로 표시한다.

실행: python -m ifety_ml.collect [--only daegu_mobile_hourly ...] [--refresh]
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
SOURCES = ROOT / "data" / "sources.json"
BASE = "https://www.data.go.kr"
UA = {"User-Agent": "Mozilla/5.0 (compatible; open-data-research)"}


def _get(client: httpx.Client, url: str, **params) -> httpx.Response:
    for attempt in range(4):
        try:
            r = client.get(url, params=params or None)
            r.raise_for_status()
            return r
        except httpx.HTTPError:
            if attempt == 3:
                raise
            time.sleep(2**attempt)
    raise AssertionError


def _field(page: str, label: str) -> str | None:
    text = html.unescape(re.sub(r"<[^>]+>", "\n", page))
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    for i, line in enumerate(lines[:-1]):
        if line == label:
            return lines[i + 1]
    return None


def _file(client: httpx.Client, page: str, pk: str) -> bytes:
    detail = re.search(r"fn_fileDataDown\('\d+',\s*'(uddi:[^']+)'", page)
    if not detail:
        raise ValueError("다운로드 식별자를 찾지 못함")
    info = _get(client, f"{BASE}/tcs/dss/selectFileDataDownload.do",
                publicDataPk=pk, publicDataDetailPk=detail[1]).json()
    if not info.get("status"):
        raise ValueError("포털이 다운로드를 거부함")
    return _get(client, f"{BASE}/cmm/cmm/fileDownload.do", atchFileId=info["atchFileId"],
                fileDetailSn=info["fileDetailSn"]).content


def _standard(client: httpx.Client, pk: str) -> bytes:
    """표준데이터는 화면의 CSV 버튼과 같은 JSON 조회를 페이지 단위로 합친다."""
    head = _get(client, f"{BASE}/download/columList.json", pk=pk, ext="CSV").json()
    rows: list = []
    total = int(head["totalCount"])
    for page in range(1, total // 10000 + 2):
        r = _get(client, f"{BASE}/download/standard.json", publicDataPk=pk,
                 colNmList=head["tableVO"]["colNmList"], totalCount=total,
                 svcTableNm=head["tableVO"]["svcTableNm"], perPage=10000, page=page).json()
        rows += r if isinstance(r, list) else next(v for v in r.values() if isinstance(v, list))
    if len(rows) != total:
        raise ValueError(f"행 수 불일치 {len(rows)} != {total}")
    names = {c["columCode"].lower(): c["columNm"] for c in head["columList"]}
    df = pd.DataFrame(rows)
    df.columns = [names.get(str(c).lower(), c) for c in df.columns]
    return df.to_csv(index=False).encode("utf-8-sig")


def fetch(name: str, meta: dict, old: dict | None, refresh: bool) -> dict:
    if old and not refresh and not old["stale"] and (RAW / old["file"]).is_file():
        return old
    page_url = f"{BASE}/data/{meta['id']}/fileData.do"
    try:
        with httpx.Client(headers=UA, timeout=40, follow_redirects=True) as c:
            page = _get(c, page_url).text
            if meta.get("kind") == "standard":
                body = _standard(c, meta["id"])
            else:
                body = _file(c, page, meta["id"])
        if len(body) < 50 or body.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
            raise ValueError("데이터 파일이 아닌 응답")
        ext = "zip" if body[:2] == b"PK" else "csv"
        (RAW / f"{name}.{ext}").write_bytes(body)
        return {
            "source_id": meta["id"], "title": meta["title"], "publisher": meta["publisher"],
            "url": page_url, "file": f"{name}.{ext}", "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "license": _field(page, "이용허락범위"), "registered": _field(page, "등록일"),
            "modified": _field(page, "수정일"), "update_cycle": _field(page, "업데이트 주기"),
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "stale": False,
        }
    except Exception as e:  # 실패해도 다른 자료 수집은 계속한다
        return {**(old or {"source_id": meta["id"], "title": meta["title"], "file": ""}),
                "stale": True, "error": f"{type(e).__name__}: {e}"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    mf = RAW / "manifest.json"
    manifest = json.loads(mf.read_text("utf-8")) if mf.exists() else {}
    src = json.loads(SOURCES.read_text("utf-8"))
    todo = {k: v for k, v in src.items() if not a.only or k in a.only}
    with ThreadPoolExecutor(3) as ex:
        for k, r in zip(todo, ex.map(lambda k: fetch(k, todo[k], manifest.get(k), a.refresh), todo)):
            manifest[k] = r
            print(f"{k:28s} {'STALE ' + r.get('error', '') if r['stale'] else 'OK'} {r.get('bytes', 0):>10} B  수정일 {r.get('modified')}  {r.get('license')}")
    mf.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")


if __name__ == "__main__":
    main()
