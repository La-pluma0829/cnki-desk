import asyncio
import time
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.domain import CAPTCHA, CLOUD, DENIED, LOGIN, SAVED, DeskError, Results
from app.files import archive
from app.main import create_app
from app.mock import MockCNKIEngine
from app.store import Store


@pytest.fixture
def engine():
    mock = MockCNKIEngine()
    mock.delay = 0.035
    return mock


@pytest.fixture
def client(tmp_path, engine):
    with TestClient(create_app(tmp_path, "mock", engine), base_url="http://localhost") as c:
        yield c


def until(client, path, predicate):
    limit = time.monotonic() + 5
    while time.monotonic() < limit:
        data = client.get("/api/" + path).json()
        if predicate(data):
            return data
        time.sleep(0.012)
    pytest.fail(f"Timed out waiting for {path}: {data}")


def session(c, state, sid=1):
    return until(c, f"sessions/{sid}", lambda x: x["session"]["status"] == state)["session"]


def search(c, kw="区域经济", **kwargs):
    res = c.post("/api/search", json={"keyword": kw, **kwargs})
    assert res.status_code == 200
    return res.json()


def configure(c, n=2, directory=None):
    response = c.put(
        "/api/settings",
        json={
            "prefetch": n,
            "icloud_enabled": directory is not None,
            "icloud_path": str(directory or ""),
        },
    )
    assert response.status_code == 200


def fetch(c, item=1):
    response = c.post("/api/download", json={"item_id": item})
    assert response.status_code == 202
    return response.json()["id"]


def saved(c, pid=1):
    return until(c, f"papers/{pid}", lambda p: p["nec_status"] == SAVED)


def test_immediate_search_pause_resume_more(client, engine):
    engine.delay = 0.09
    first = search(client, scope="学术期刊", year_from=2022, year_to=2025)
    s = first["session"]
    assert (s["cached_pages"], s["cached_items"], s["total"], s["status"], s["target"]) == (
        1,
        10,
        67,
        "running",
        3,
    )
    assert s["scope"] == "学术期刊" and s["created"]
    assert all(2022 <= int(r["year"]) <= 2025 for r in first["items"])
    client.post("/api/sessions/1/pause")
    time.sleep(0.15)
    assert session(client, "paused")["cached_pages"] == 1
    assert client.get("/api/sessions/1").json()["items"] == first["items"]
    client.post("/api/sessions/1/resume")
    assert session(client, "done")["cached_items"] == 30
    third = client.get("/api/sessions/1?page=3").json()["items"]
    assert [r["rank"] for r in third] == list(range(21, 31))
    assert third[0]["url"].startswith("https://kns.cnki.net/") and third[0]["dedup_key"]
    client.post("/api/sessions/1/more")
    assert session(client, "done")["cached_pages"] == 5
    client.post("/api/sessions/1/more")
    assert session(client, "done")["cached_items"] == 67
    assert client.post("/api/sessions/1/more").json()["exhausted"] == 1


def test_sort_new_session_and_persistence(tmp_path, engine):
    with TestClient(create_app(tmp_path, "mock", engine), base_url="http://localhost") as c:
        configure(c, 0)
        first = search(c)
        assert first["session"]["status"] == "done"
        second = search(c, sort="发表时间")
        assert second["session"]["id"] != first["session"]["id"]
        assert second["items"][1]["url"] != first["items"][1]["url"]
        years = [r["year"] for r in second["items"]]
        assert years == sorted(years, reverse=True)
    with TestClient(create_app(tmp_path, "mock", engine), base_url="http://localhost") as c:
        assert c.get("/api/settings").json()["prefetch"] == 0
        assert c.get("/api/sessions/1").json() == first
        c.post("/api/sessions/1/more")
        assert session(c, "done")["cached_pages"] == 2
    with TestClient(create_app(tmp_path, "real"), base_url="http://localhost") as c:
        assert c.get("/api/sessions").json() == []
        assert c.get("/api/sessions/1").status_code == 404


def test_identity_and_number_guards(tmp_path):
    s = Store(tmp_path, "mock")
    try:
        s.run("INSERT INTO sessions(mode,target) VALUES('mock',3)")
        row = dict(
            title="甲", authors="", journal="学报", year="2025", url="https://kns.cnki.net/p?v=1"
        )
        b = dict(row, title="乙", url="https://kns.cnki.net/p?v=2")
        first = s.cache(s.get("sessions", 1), Results(6, [row, row, b], 1))
        assert first["cached_items"] == 2
        assert [r["rank"] for r in s.page(1)["items"]] == [1, 3]
        for bad in (
            Results(6, [row], 2),
            Results(6, [dict(row, url=row["url"] + "2")], 2),
            Results(6, [b], 3),
            Results(6, [], 2),
        ):
            with pytest.raises(DeskError):
                s.cache(first, bad)
        good = dict(row, title="丙", url=row["url"] + "4")
        with pytest.raises(DeskError):
            s.cache(first, Results(6, [good, dict(row, url="file:///etc")], 2))
        assert s.page(1, 2)["items"] == []
        assert s.get("sessions", 1) == first
    finally:
        s.db.close()


def test_repeat_and_empty(client):
    search(client, "重复")
    assert session(client, "error")["cached_pages"] == 1
    assert client.get("/api/sessions/1?page=2").json()["items"] == []
    result = search(client, "空结果")
    assert result["session"]["total"] == 0 and result["items"] == []


@pytest.mark.parametrize("kw,reason,kept", [("登录", LOGIN, 0), ("验证", CAPTCHA, 1)])
def test_auth_keeps_cache(client, kw, reason, kept):
    search(client, kw)
    state = session(client, "paused")
    assert (state["reason"], state["cached_pages"]) == (reason, kept)
    assert client.get("/api/health").json()["auth"] == reason
    assert client.post("/api/sessions/1/resume").status_code == 409
    assert client.post("/api/browser/manual").json()["headed"]
    assert not client.post("/api/browser/resume").json()["headed"]
    assert session(client, "done")["cached_items"] == 30


def test_auth_download_and_permission_is_per_paper(client):
    configure(client, 0)
    search(client, "下载验证")
    fetch(client)
    until(client, "papers/1", lambda p: p["nec_status"] == CAPTCHA)
    assert client.get("/api/papers/1/file").status_code == 404
    client.post("/api/browser/resume")
    assert saved(client)["filename"]
    items = search(client, "无权限")["items"]
    fetch(client, items[0]["id"])
    until(client, "papers/2", lambda p: p["nec_status"] == DENIED)
    assert not client.get("/api/health").json()["auth"]
    assert len(client.get("/api/library").json()) == 1


def test_serial_fifo_and_dedup(tmp_path):
    class Traced(MockCNKIEngine):
        delay = 0.025
        events = []

        async def search(self, s, n):
            self.events.append(f"s{n}")
            page = await super().search(s, n)
            self.events.append(f"e{n}")
            return page

        async def download(self, p, path):
            self.events.append(f"d{p['id']}")
            await asyncio.sleep(0.03)
            path.write_bytes(b"CAJ\x00" + b"0" * 200)
            self.events.append(f"f{p['id']}")
            return {}

    trace = Traced()
    with TestClient(create_app(tmp_path, "mock", trace), base_url="http://localhost") as c:
        search(c)
        assert fetch(c) == fetch(c) == 1
        fetch(c, 2)
        p1, p2 = saved(c), saved(c, 2)
        session(c, "done")
        assert trace.events == ["s1", "e1", "s2", "e2", "d1", "f1", "d2", "f2", "s3", "e3"]
        assert p1["filename"] == p2["filename"] and p2["duplicate"]
        assert len(list((tmp_path / "files/originals").iterdir())) == 1
        assert "attachment" in c.get("/api/papers/2/file").headers["content-disposition"]


@pytest.mark.parametrize("issue", ["missing", "unwritable", "ok"])
def test_cloud_delivery(client, tmp_path, monkeypatch, issue):
    folder = tmp_path / "cloud"
    monkeypatch.setenv("CNKI_DESK_SYNC_ROOT", str(tmp_path))
    if issue != "missing":
        folder.mkdir()
    if issue == "unwritable":

        def deny(*args):
            raise PermissionError

        monkeypatch.setattr("app.files.shutil.copyfileobj", deny)
    configure(client, 0, folder)
    search(client)
    fetch(client)
    p = until(client, "papers/1", lambda p: p["icloud_status"] not in ("交付中", "未启用"))
    assert p["nec_status"] == SAVED and p["saved_at"]
    local = (tmp_path / "files/originals" / p["filename"]).read_bytes()
    assert not list((tmp_path / "files/inbox").iterdir())
    if issue == "ok":
        assert p["icloud_status"] == CLOUD
        assert next(folder.glob("*.pdf")).read_bytes() == local
    else:
        assert "失败" in p["icloud_status"]
        assert not list(folder.glob("*"))
    assert client.get("/api/papers/1/file").content == local
    if issue == "missing":
        folder.mkdir()
        client.post("/api/papers/1/download")
        retry = until(client, "papers/1", lambda p: p["icloud_status"] == CLOUD)
        assert p["saved_at"] == retry["saved_at"]


@pytest.mark.parametrize(
    "name,body",
    [
        ("a", b""),
        ("a", b"<html>login</html>" * 50),
        ("a.pdf", b"%PDF-1.3" + b"a" * 200),
        ("a.caj", b"CAJ\x00"),
        ("a.crdownload", b"CAJ\x00" + b"0" * 100),
    ],
)
def test_invalid_file(tmp_path, name, body):
    path = tmp_path / name
    path.write_bytes(body)
    with pytest.raises(DeskError):
        archive(path, tmp_path)


def test_library_pdf_notes_and_filters(client):
    configure(client, 0)
    result = search(client)["items"][0]
    client.post("/api/reading", json={"item_id": result["id"], "memo": "项目资料"})
    fetch(client)
    p = saved(client)
    assert p["icloud_status"] == "未启用" and p["memo"] == "项目资料"
    file = client.get("/api/papers/1/file")
    assert file.content.startswith(b"%PDF-") and len(PdfReader(BytesIO(file.content)).pages) == 3
    assert "inline" in file.headers["content-disposition"]
    assert (
        "attachment"
        in client.get("/api/papers/1/file?download=true").headers["content-disposition"]
    )
    assert client.get("/api/papers/1/file", headers={"Range": "bytes=0-3"}).content == b"%PDF"
    changes = dict(tags="区域,就业", favorite=True, notes="阅读笔记", progress=2, reading=False)
    assert client.patch("/api/papers/1", json=changes).status_code == 200
    assert client.get("/api/reading").json() == []
    for q in (p["title"], p["authors"], p["journal"]):
        params = dict(q=q, year=p["year"], tag="就业", favorite=True)
        row = client.get("/api/library", params=params).json()[0]
        assert all(row[k] == v for k, v in changes.items())
    assert not client.get("/api/library?year=1999").json()
    assert client.patch("/api/papers/1", json={"filename": "bad"}).status_code == 422


def test_manual_url_and_validation(client):
    for url in (
        "file:///tmp/a",
        "https://cnki.net.bad.com/a",
        "http://localhost",
        "https://cnki.net@localhost/",
        "https://localhost\\@cnki.net/",
    ):
        assert client.post("/api/reading", json={"url": url}).status_code == 422
    url = "https://kns.cnki.net/kcms2/article/abstract?filename=ABC&dbcode=CJFD"
    for suffix in ("", "&foo=other"):
        assert (
            client.post("/api/reading", json={"url": url + suffix, "memo": "待核对"}).json()["id"]
            == 1
        )
    assert len(client.get("/api/reading").json()) == 1
    client.post("/api/papers/1/download")
    assert saved(client)["memo"] == "待核对"
    assert (
        client.post(
            "/api/search", json={"keyword": "x", "year_from": 2025, "year_to": 2024}
        ).status_code
        == 422
    )
    assert (
        client.post("/api/browser/manual", headers={"Origin": "https://other.test"}).status_code
        == 403
    )


def test_web(client):
    home = client.get("/")
    for title in ("检索与缓存", "待读清单", "我的文献", "阅读与设置"):
        assert title in home.text
    assert "default-src 'self'" in home.headers["content-security-policy"]
    assert "pdfjs-dist" not in client.get("/app.js").text
    assert client.get("/style.css").status_code == 200
    assert client.get("/data/library.db").status_code == 404
    assert client.get("/api/health").json()["engine"] == "mock"


def test_changed_sync_root_preserves_local_archive(tmp_path, monkeypatch, engine):
    root = tmp_path / "sync"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setenv("CNKI_DESK_SYNC_ROOT", str(root))
    with TestClient(create_app(tmp_path, "mock", engine), base_url="http://localhost") as client:
        configure(client, 0, root)
        root.rmdir()
        try:
            root.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("Directory symlink creation unavailable")
        search(client)
        fetch(client)
        paper = until(client, "papers/1", lambda p: "失败" in p["icloud_status"])
        assert paper["nec_status"] == SAVED
        assert client.get("/api/papers/1/file").content.startswith(b"%PDF")
        assert not list(outside.iterdir())
