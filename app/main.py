import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .domain import WAITING, cnki_url
from .files import delivery_directory, friendly_name
from .mock import MockCNKIEngine
from .real import RealCNKIEngine
from .security import allowed_hosts, api_token, authorized, check_startup, valid_host
from .store import Store
from .worker import Worker

ROOT = Path(__file__).resolve().parents[1]
SQL_MAX = 2**63 - 1
RecordId = Annotated[int, Field(ge=1, le=SQL_MAX)]
Year = Annotated[int, Field(ge=1000, le=2100)]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Search(Form):
    keyword: str = Field(min_length=1, max_length=100)
    scope: Literal["主题", "篇名", "关键词", "作者", "学术期刊"] = "主题"
    year_from: Year | None = None
    year_to: Year | None = None
    sort: Literal["相关度", "发表时间", "被引"] = "相关度"

    @model_validator(mode="after")
    def dates(self):
        if self.year_from and self.year_to and self.year_from > self.year_to:
            raise ValueError("起始年份不能大于结束年份")
        return self


class Settings(Form):
    prefetch: int = Field(default=2, ge=0, le=10)
    icloud_enabled: bool = False
    icloud_path: str = Field(default="", max_length=500)


class Source(Form):
    item_id: RecordId | None = None
    url: str = Field(default="", max_length=8192)
    title: str = Field(default="", max_length=300)
    memo: str | None = Field(default=None, max_length=5000)


class Edit(Form):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    authors: str | None = None
    journal: str | None = None
    tags: str | None = None
    favorite: bool | None = None
    notes: str | None = None
    reading: bool | None = None
    memo: str | None = None
    progress: int | None = Field(default=None, ge=1, le=100000)


def create_app(root=ROOT, mode=None, engine=None):
    mode = mode or os.getenv("CNKI_DESK_ENGINE", "real").lower()
    if mode not in ("mock", "real"):
        raise ValueError("CNKI_DESK_ENGINE must be real or mock")

    @asynccontextmanager
    async def lifespan(app):
        nonlocal store, worker
        check_startup()
        store = Store(root, mode)
        browser = engine or (MockCNKIEngine() if mode == "mock" else RealCNKIEngine(root))
        worker = Worker(store, browser)
        try:
            yield
        finally:
            await worker.close()
            store.db.close()

    store = worker = None
    token = api_token()
    hosts = allowed_hosts()
    app = FastAPI(
        title="CNKI-Desk",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None if token else "/openapi.json",
    )

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if not valid_host(request.headers, hosts):
            return JSONResponse({"detail": "不允许的主机"}, status_code=403)
        origins = request.headers.getlist("origin")
        if (
            request.method not in ("GET", "HEAD")
            and origins
            and origins != [f"{request.scope['scheme']}://{request.headers['host']}"]
        ):
            return JSONResponse({"detail": "仅允许同源操作"}, status_code=403)
        path = request.scope["path"]
        prefix = request.scope.get("root_path", "")
        if (
            token
            and path.startswith(("/api/", prefix + "/api/"))
            and not authorized(request.headers, token)
        ):
            return JSONResponse(
                {"detail": "需要有效的访问令牌"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-src 'self' blob:; object-src 'self' blob:; "
            "base-uri 'none'; frame-ancestors 'self'; form-action 'self'"
        )
        return response

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"detail": "未找到记录"}, status_code=404)

    @app.get("/api/health")
    async def health():
        return dict(
            status="ok",
            engine=mode,
            auth=worker.blocked,
            headed=worker.headed,
            busy=worker.busy,
            queued=worker.queue.qsize(),
            held=len(worker.held),
        )

    @app.get("/api/settings")
    async def settings():
        return dict(engine=mode, **store.settings())

    @app.put("/api/settings")
    async def configure(form: Settings):
        previous = store.settings()
        if "prefetch" not in form.model_fields_set:
            form.prefetch = previous["prefetch"]
        if not form.model_fields_set.intersection({"icloud_path", "icloud_enabled"}):
            form.icloud_enabled = previous["icloud_enabled"]
            form.icloud_path = previous["icloud_path"]
        elif form.icloud_enabled or form.icloud_path:
            try:
                delivery_directory(form.icloud_path, worker.sync_root)
            except (OSError, ValueError, RuntimeError) as error:
                # Disabling must work even when a previously saved path is now invalid.
                if form.icloud_enabled or (
                    not previous["icloud_enabled"] and form.icloud_path != previous["icloud_path"]
                ):
                    raise HTTPException(422, "请使用 CNKI_DESK_SYNC_ROOT 内的本机目录") from error
                form.icloud_path = ""
        store.run("UPDATE settings SET value=? WHERE mode=?", form.model_dump_json(), mode)
        return await settings()

    @app.post("/api/browser/{action}")
    async def control(action: Literal["manual", "resume"]):
        error = await worker.submit(action, wait=True)
        if error:
            raise HTTPException(503, error)
        return await health()

    @app.post("/api/search")
    async def search(form: Search):
        sid = store.run(
            """INSERT INTO sessions(mode,keyword,scope,year_from,year_to,sort,target,status)
            VALUES(?,?,?,?,?,?,?,'running')""",
            mode,
            form.keyword,
            form.scope,
            form.year_from,
            form.year_to,
            form.sort,
            1 + store.settings()["prefetch"],
        ).lastrowid
        await worker.submit("search", sid, wait=True)
        return store.page(sid)

    @app.get("/api/sessions")
    async def sessions():
        return store.all("SELECT * FROM sessions WHERE mode=? ORDER BY id DESC", mode)

    @app.get("/api/sessions/{sid}")
    async def cached(sid: RecordId, page: int = Query(1, ge=1, le=SQL_MAX)):
        return store.page(sid, page)

    @app.post("/api/sessions/{sid}/{action}")
    async def prefetch(sid: RecordId, action: Literal["pause", "resume", "more"]):
        session = store.get("sessions", sid)
        if worker.blocked:
            raise HTTPException(409, worker.blocked)
        if action == "pause":
            if session["status"] == "running":
                return store.update("sessions", sid, status="paused", reason="用户暂停")
        elif not session["exhausted"]:
            target = session["target"]
            if action == "more":
                target = max(target, session["cached_pages"]) + max(1, store.settings()["prefetch"])
            if target > session["cached_pages"]:
                if session["status"] != "running":
                    worker.submit("search", sid)
                return store.update("sessions", sid, status="running", reason="", target=target)
        return session

    def source(form):
        if form.item_id is not None:
            rows = store.all(
                """SELECT r.* FROM results r JOIN sessions s ON r.session_id=s.id
                              WHERE r.id=? AND s.mode=?""",
                form.item_id,
                mode,
            )
            if not rows:
                raise HTTPException(404, "未找到题录")
            return rows[0]
        if not cnki_url(form.url):
            raise HTTPException(422, "请输入有效的 cnki.net 文献链接")
        return dict(url=form.url, title=form.title or form.url)

    @app.get("/api/reading")
    async def reading():
        return store.all("SELECT * FROM papers WHERE mode=? AND reading=1 ORDER BY id DESC", mode)

    @app.post("/api/reading")
    async def add(form: Source):
        return store.save(source(form), reading=True, memo=form.memo)

    @app.get("/api/library")
    async def library(q: str = "", year: str = "", tag: str = "", favorite: bool = False):
        return store.all(
            """SELECT * FROM papers WHERE mode=? AND filename IS NOT NULL
            AND instr(lower(title||' '||authors||' '||journal||' '||year||' '||tags),lower(?))>0
            AND (?='' OR year=?) AND instr(lower(tags),lower(?))>0 AND favorite>=?
            ORDER BY saved_at DESC, id DESC""",
            mode,
            q.strip(),
            year,
            year,
            tag,
            favorite,
        )

    @app.get("/api/papers/{pid}")
    async def paper(pid: RecordId):
        return store.get("papers", pid)

    @app.patch("/api/papers/{pid}")
    async def edit(pid: RecordId, form: Edit):
        return store.update("papers", pid, **form.model_dump(exclude_none=True))

    def enqueue(record):
        pid = record["id"]
        if worker.blocked:
            raise HTTPException(409, worker.blocked)
        if pid in worker.downloads:
            return record
        if record["filename"] and (store.originals / record["filename"]).is_file():
            if not store.settings()["icloud_enabled"]:
                return record
        else:
            record = store.update("papers", pid, nec_status=WAITING)
        worker.downloads.add(pid)
        worker.submit("download", pid)
        return record

    @app.post("/api/download", status_code=202)
    async def fetch(form: Source):
        return enqueue(store.save(source(form), reading=True, memo=form.memo))

    @app.post("/api/papers/{pid}/download", status_code=202)
    async def retry(pid: RecordId):
        return enqueue(store.get("papers", pid))

    @app.get("/api/papers/{pid}/file")
    async def file(pid: RecordId, download: bool = False):
        record = store.get("papers", pid)
        path = store.originals / (record["filename"] or "")
        if not path.is_file():
            raise HTTPException(404, "本地尚无原文件")
        pdf = path.suffix == ".pdf"
        return FileResponse(
            path,
            media_type="application/pdf" if pdf else "application/octet-stream",
            filename=friendly_name(record["title"], path),
            content_disposition_type="attachment" if download or not pdf else "inline",
        )

    app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
    return app


app = create_app()
