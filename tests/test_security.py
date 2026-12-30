import sys

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import Headers

from app.files import deliver, digest, friendly_name
from app.main import create_app
from app.run import main
from app.security import allowed_hosts, valid_host


def desk(root):
    return TestClient(create_app(root, "mock"), base_url="http://localhost")


def test_hosts_and_origins(tmp_path, monkeypatch):
    monkeypatch.setenv("CNKI_DESK_ALLOWED_HOSTS", "desk.test, 192.168.1.20, ::2, *")
    with desk(tmp_path) as client:
        for host in (
            "localhost",
            "LOCALHOST:8765",
            "127.0.0.1",
            "[::1]:80",
            "desk.test",
            "192.168.1.20:8765",
            "[::2]",
        ):
            assert client.get("/api/health", headers={"Host": host}).status_code == 200
        for host in (
            "other.test:8765",
            "localhost.other.test",
            "localhost@desk.test",
            "localhost/",
            "localhost:",
            "localhost:-1",
            "localhost:65536",
            "localhost:0",
            "localhost:80:80",
            "0.0.0.0",
            "[::]",
            "[localhost]",
            "::1",
            "127.0.0.1.",
            "localhost#x",
            "localhost,desk.test",
            "*",
            "",
        ):
            headers = {"Host": host, "Origin": "http://" + host}
            assert client.get("/app.js", headers=headers).status_code == 403
            assert client.post("/api/browser/manual", headers=headers).status_code == 403
        for origin in ("null", "https://other.test", "http://localhost:99"):
            assert client.post("/api/browser/manual", headers={"Origin": origin}).status_code == 403
        assert (
            client.post("/api/browser/manual", headers={"Origin": "http://localhost"}).status_code
            == 200
        )
        assert (
            client.get("/", headers=[("Host", "localhost"), ("Host", "localhost")]).status_code
            == 403
        )
        assert not valid_host(Headers(), allowed_hosts())


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "", "192.168.1.2", "127.0.0.2", "desk.test"])
def test_remote_startup(tmp_path, monkeypatch, host):
    monkeypatch.setenv("CNKI_DESK_API_TOKEN", "   ")
    monkeypatch.setenv("CNKI_DESK_HOST", host)
    with pytest.raises(RuntimeError, match="CNKI_DESK_API_TOKEN"), desk(tmp_path):
        pass
    monkeypatch.delenv("CNKI_DESK_HOST")
    for args in (["--host", host], ["--host=" + host]):
        monkeypatch.setattr(sys, "argv", ["uvicorn", "app.main:app", *args])
        with pytest.raises(RuntimeError, match="CNKI_DESK_API_TOKEN"), desk(tmp_path):
            pass


def test_launcher(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["app.run", "--host", "0.0.0.0"])
    with pytest.raises(SystemExit):
        main()
    assert "CNKI_DESK_API_TOKEN" in capsys.readouterr().err
    calls = []
    monkeypatch.setattr("app.run.uvicorn.run", lambda app, **options: calls.append(options))
    monkeypatch.setenv("CNKI_DESK_API_TOKEN", "test-only")
    main()
    assert calls[-1]["host"] == "0.0.0.0"
    monkeypatch.setattr(sys, "argv", ["app.run"])
    main()
    assert calls[-1]["host"] == "127.0.0.1" and calls[-1]["port"] == 8765
    assert "test-only" not in str(capsys.readouterr())


@pytest.mark.parametrize("host", ["127.0.0.1", "0.0.0.0"])
def test_bearer(tmp_path, monkeypatch, host):
    monkeypatch.setenv("CNKI_DESK_HOST", host)
    monkeypatch.setenv("CNKI_DESK_API_TOKEN", "test-only")
    with desk(tmp_path) as client:
        assert client.get("/").status_code == 200
        for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
            assert client.get(path).status_code == 404
        assert client.get("/api/health", headers={"Host": "other.test"}).status_code == 403
        assert client.post("/api/search", headers={"Origin": "null"}).status_code == 403
        for path in ("health", "settings", "papers/1/file", "library", "unknown"):
            assert client.get("/api/" + path).status_code == 401
        for value in ("Bearer wrong", "Basic test-only", "test-only"):
            assert client.post("/api/search", headers={"Authorization": value}).status_code == 401
        headers = {"Authorization": "Bearer test-only"}
        assert client.get("/api/health", headers=headers).status_code == 200
        assert client.post("/api/browser/manual", headers=headers).status_code == 200


def test_sync_settings(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    with desk(tmp_path) as client:

        def save(folder, enabled=True):
            return client.put(
                "/api/settings",
                json={"prefetch": 1, "icloud_enabled": enabled, "icloud_path": str(folder)},
            )

        assert save(root).status_code == 422
        monkeypatch.setenv("CNKI_DESK_SYNC_ROOT", str(root))
        for invalid in (
            tmp_path / "root-evil",
            root / ".." / "outside",
            "",
            "relative",
            "//server/share",
            r"\\server\share",
            str(root) + "\0",
        ):
            assert save(invalid).status_code == 422
        assert save(root).status_code == 200
        assert save(root / "subfolder").status_code == 200
        monkeypatch.delenv("CNKI_DESK_SYNC_ROOT")
        assert client.put("/api/settings", json={"prefetch": 3}).json()["prefetch"] == 3
        assert save(root, False).json()["icloud_path"] == ""
        assert save("", False).json()["icloud_enabled"] is False


def test_delivery_rechecks(tmp_path, monkeypatch):
    root = tmp_path / "root"
    folder = root / "sub"
    folder.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    source = tmp_path / "file"
    source.write_bytes(b"content")
    file = source.rename(tmp_path / (digest(source) + ".pdf"))
    with pytest.raises(ValueError):
        deliver(file, "paper", folder)
    monkeypatch.setenv("CNKI_DESK_SYNC_ROOT", str(root))
    with pytest.raises(ValueError):
        deliver(file, "paper", outside)
    with desk(tmp_path) as client:
        data = {"prefetch": 1, "icloud_enabled": True, "icloud_path": str(folder)}
        assert client.put("/api/settings", json=data).status_code == 200
        folder.rmdir()
        try:
            folder.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("Directory symlink creation unavailable")
        assert client.put("/api/settings", json=data).status_code == 422
        with pytest.raises(ValueError):
            deliver(file, "paper", folder)
        dest = root / friendly_name("paper", file)
        dest.symlink_to(outside / "missing")
        with pytest.raises(OSError):
            deliver(file, "paper", root)
        assert not list(outside.iterdir())


@pytest.mark.parametrize("number", [-1, 0, 2**63, 10**40])
def test_sql_bounds(tmp_path, number):
    with desk(tmp_path) as client:
        for path in (
            f"papers/{number}",
            f"papers/{number}/file",
            f"sessions/{number}",
            f"sessions/1?page={number}",
        ):
            assert client.get("/api/" + path).status_code == 422
        for path in (f"papers/{number}/download", f"sessions/{number}/more"):
            assert client.post("/api/" + path).status_code == 422
        for path in ("reading", "download"):
            assert client.post("/api/" + path, json={"item_id": number}).status_code == 422
        assert client.get(f"/api/papers/{2**63 - 1}").status_code == 404
