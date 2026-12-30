import asyncio
from contextlib import suppress
from datetime import datetime, timezone
from uuid import uuid4

from .domain import CLOUD, SAVED, WAITING, Blocked, DeskError
from .files import archive, configured_root, deliver


class Worker:
    """One FIFO. Each prefetch turn is exactly one page."""

    def __init__(self, store, engine):
        self.store = store
        self.sync_root = configured_root()
        self.engine = engine
        self.queue = asyncio.Queue()
        self.blocked = ""
        self.held = []
        self.downloads = set()
        self.searches = set()
        self.headed = False
        self.busy = ""
        self.task = asyncio.create_task(self.run())

    def submit(self, kind, ident=None, wait=False):
        if kind == "search":
            if ident in self.searches:
                return
            self.searches.add(ident)
        future = asyncio.get_running_loop().create_future() if wait else None
        self.queue.put_nowait((kind, ident, future))
        return future

    def hold(self, kind, ident):
        if kind == "search":
            self.store.update("sessions", ident, status="paused", reason=self.blocked)
        else:
            self.store.update("papers", ident, nec_status=self.blocked)
        self.held.append((kind, ident))

    async def run(self):
        while True:
            kind, ident, future = await self.queue.get()
            self.busy = kind
            failure = ""
            try:
                if kind == "manual":
                    await asyncio.wait_for(self.engine.manual(), 60)
                    self.blocked = self.blocked or "人工操作中"
                    self.headed = True
                elif kind == "resume":
                    await self.engine.resume()
                    self.headed = False
                    self.blocked = ""
                    for job, key in self.held:
                        if job == "search":
                            self.store.update("sessions", key, status="running", reason="")
                        else:
                            self.store.update("papers", key, nec_status=WAITING)
                        self.submit(job, key)
                    self.held.clear()
                elif kind == "search" and self.store.get("sessions", ident)["status"] != "running":
                    continue
                elif self.blocked and not (
                    kind == "download" and self.store.get("papers", ident)["filename"]
                ):
                    self.hold(kind, ident)
                elif kind == "search":
                    await self.search(ident)
                else:
                    await self.download(ident)
            except Blocked as exc:
                self.blocked = str(exc)
                self.hold(kind, ident)
            except Exception as exc:
                failure = (
                    str(exc)
                    if isinstance(exc, DeskError)
                    else f"操作失败（{type(exc).__name__}），请检查网络、浏览器或磁盘"
                )
                if kind == "search":
                    self.store.update("sessions", ident, status="error", reason=failure)
                elif kind == "download":
                    self.store.update("papers", ident, nec_status=failure)
                elif kind == "manual":
                    self.blocked = self.blocked or "打开失败，请检查本地主机桌面"
            finally:
                if kind == "search":
                    self.searches.discard(ident)
                    if self.store.get("sessions", ident)["status"] == "running":
                        self.submit(kind, ident)
                if kind == "download" and (kind, ident) not in self.held:
                    self.downloads.discard(ident)
                if future and not future.done():
                    future.set_result(failure)
                self.busy = ""
                self.queue.task_done()

    async def search(self, sid):
        session = self.store.get("sessions", sid)
        page = session["cached_pages"] + 1
        if page > 1:
            session["last_marker"] = self.store.run(
                "SELECT marker FROM results WHERE session_id=? AND page=? ORDER BY rank LIMIT 1",
                sid,
                page - 1,
            ).fetchone()[0]
        result = await asyncio.wait_for(self.engine.search(session, page), 120)
        current = self.store.get("sessions", sid)
        if current["status"] != "running":
            return
        self.store.cache(current, result)

    async def download(self, pid):
        paper = self.store.get("papers", pid)
        duplicate = paper["duplicate"]
        if paper["filename"] and (self.store.originals / paper["filename"]).is_file():
            dest = self.store.originals / paper["filename"]
        else:
            self.store.update("papers", pid, nec_status="下载中")
            inbox = self.store.inbox / uuid4().hex
            try:
                info = await asyncio.wait_for(self.engine.download(paper, inbox), 180)
                dest, duplicate = await asyncio.to_thread(archive, inbox, self.store.originals)
            finally:
                inbox.unlink(missing_ok=True)
            paper = self.store.update(
                "papers",
                pid,
                filename=dest.name,
                duplicate=duplicate,
                saved_at=datetime.now(timezone.utc).isoformat(),
                nec_status=SAVED,
                **info,
            )
        settings = self.store.settings()
        if settings["icloud_enabled"]:
            self.store.update("papers", pid, icloud_status="交付中")
            try:
                await asyncio.to_thread(
                    deliver, dest, paper["title"], settings["icloud_path"], self.sync_root
                )
                status = CLOUD
            except (OSError, ValueError, RuntimeError):
                status = "外部同步目录交付失败，请检查路径和写入权限"
            self.store.update("papers", pid, icloud_status=status)

    async def close(self):
        self.task.cancel()
        with suppress(asyncio.CancelledError):
            await self.task
        await self.engine.close()
