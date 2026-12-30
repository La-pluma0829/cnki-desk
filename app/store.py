import json
import os
import sqlite3

from .domain import CLOUD, SAVED, DeskError, cnki_url, identity, row_marker

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS settings (
 mode TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 id INTEGER PRIMARY KEY, mode TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
 keyword TEXT, scope TEXT, year_from INTEGER, year_to INTEGER, sort TEXT,
 total INTEGER, cached_pages INTEGER DEFAULT 0, cached_items INTEGER DEFAULT 0,
 scanned INTEGER DEFAULT 0, target INTEGER, status TEXT DEFAULT 'idle',
 reason TEXT DEFAULT '', exhausted INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS results (
 id INTEGER PRIMARY KEY, session_id INTEGER REFERENCES sessions(id),
 page INTEGER, rank INTEGER, dedup_key TEXT, url TEXT, title TEXT,
 authors TEXT, journal TEXT, year TEXT, marker TEXT,
 UNIQUE(session_id, dedup_key), UNIQUE(session_id, rank)
);
CREATE INDEX IF NOT EXISTS result_pages ON results(session_id,page);
CREATE TABLE IF NOT EXISTS papers (
 id INTEGER PRIMARY KEY, mode TEXT, dedup_key TEXT, url TEXT, title TEXT,
 authors TEXT, journal TEXT, year TEXT, reading INTEGER DEFAULT 0, memo TEXT DEFAULT '',
 tags TEXT DEFAULT '', favorite INTEGER DEFAULT 0, notes TEXT DEFAULT '',
 progress INTEGER DEFAULT 1, nec_status TEXT DEFAULT '待获取', icloud_status TEXT DEFAULT '未启用',
 filename TEXT, saved_at TEXT, duplicate INTEGER DEFAULT 0,
 UNIQUE(mode,dedup_key)
);
"""


class Store:
    def __init__(self, root, mode):
        self.mode = mode
        self.inbox = root / "files/inbox"
        self.originals = root / "files/originals"
        for folder in (root / "data", root / "files", self.inbox, self.originals):
            folder.mkdir(parents=True, exist_ok=True)
            if os.name == "posix":
                folder.chmod(0o700)
        database = root / "data/library.db"
        if os.name == "posix":
            database.touch(mode=0o600, exist_ok=True)
            database.chmod(0o600)
        self.db = sqlite3.connect(database, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        # Normalize legacy success labels while preserving existing database columns.
        self.run("UPDATE papers SET nec_status=? WHERE nec_status LIKE '已保存到 %'", SAVED)
        self.run("UPDATE papers SET icloud_status=? WHERE icloud_status LIKE '已交给 %'", CLOUD)
        self.run(
            "UPDATE sessions SET status='paused', reason='服务重启，请继续' "
            "WHERE mode=? AND status IN ('idle','running')",
            mode,
        )
        self.run(
            "UPDATE papers SET nec_status='服务重启，请重试' WHERE mode=? "
            "AND nec_status IN ('排队中','下载中')",
            mode,
        )
        self.run(
            "UPDATE papers SET icloud_status='交付中断，请重试' WHERE mode=? "
            "AND icloud_status='交付中'",
            mode,
        )
        self.run(
            "INSERT OR IGNORE INTO settings VALUES(?,?)",
            mode,
            json.dumps(dict(prefetch=2, icloud_enabled=False, icloud_path="")),
        )

    def run(self, sql, *args):
        return self.db.execute(sql, args)

    def all(self, sql, *args):
        return [dict(row) for row in self.run(sql, *args)]

    def settings(self):
        return json.loads(
            self.run("SELECT value FROM settings WHERE mode=?", self.mode).fetchone()[0]
        )

    def get(self, table, ident):
        row = self.run(f"SELECT * FROM {table} WHERE id=? AND mode=?", ident, self.mode).fetchone()
        if not row:
            raise KeyError(ident)
        return dict(row)

    def update(self, table, ident, **fields):
        # Callers supply only internal column names or validated model fields.
        if fields:
            setters = ", ".join(f"{column}=?" for column in fields)
            self.run(
                f"UPDATE {table} SET {setters} WHERE id=? AND mode=?",
                *fields.values(),
                ident,
                self.mode,
            )
        return self.get(table, ident)

    def page(self, sid, page=1):
        session = self.get("sessions", sid)
        items = self.all(
            """SELECT r.*, p.id paper_id,p.reading,p.nec_status,p.icloud_status
            FROM results r LEFT JOIN papers p ON p.dedup_key=r.dedup_key AND p.mode=?
            WHERE session_id=? AND page=? ORDER BY rank""",
            self.mode,
            sid,
            page,
        )
        return dict(session=session, page=page, items=items)

    def cache(self, session, result):
        sid = session["id"]
        page = session["cached_pages"] + 1
        rows = result.rows
        if result.number != page or (not rows and (result.total or page > 1)):
            raise DeskError("翻页校验失败，未写入缓存")
        if page > 1 and result.total != session["total"]:
            raise DeskError("知网结果总数已变化，请重新检索")
        if (
            rows
            and self.run(
                "SELECT 1 FROM results WHERE session_id=? AND (marker=? OR dedup_key=?)",
                sid,
                row_marker(rows[0]),
                identity(rows[0]["url"]),
            ).fetchone()
        ):
            raise DeskError("页面重复，已停止预读")
        scanned = session["scanned"] + len(rows)
        if scanned > result.total:
            raise DeskError("结果总数异常，请核对知网页面")
        self.run("BEGIN")
        with self.db:
            added = 0
            for rank, row in enumerate(rows, session["scanned"] + 1):
                if not cnki_url(row["url"]) or not row["title"]:
                    raise DeskError("题录或来源链接异常，请检查页面结构")
                added += self.run(
                    """INSERT OR IGNORE INTO results
                    (session_id,page,rank,dedup_key,url,title,authors,journal,year,marker)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    sid,
                    page,
                    rank,
                    identity(row["url"]),
                    row["url"],
                    row["title"],
                    row["authors"],
                    row["journal"],
                    row["year"],
                    row_marker(row),
                ).rowcount
            exhausted = scanned == result.total
            return self.update(
                "sessions",
                sid,
                total=result.total,
                scanned=scanned,
                cached_pages=page,
                cached_items=session["cached_items"] + added,
                exhausted=exhausted,
                reason="",
                status="done" if exhausted or page >= session["target"] else "running",
            )

    def save(self, item, reading=False, memo=None):
        key = identity(item["url"])
        self.run(
            """INSERT INTO papers(mode,dedup_key,url,title,authors,journal,year)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(mode,dedup_key) DO UPDATE SET url=excluded.url""",
            self.mode,
            key,
            item["url"],
            item["title"],
            item.get("authors", ""),
            item.get("journal", ""),
            item.get("year", ""),
        )
        pid = self.run(
            "SELECT id FROM papers WHERE mode=? AND dedup_key=?", self.mode, key
        ).fetchone()[0]
        fields = {}
        if reading:
            fields["reading"] = True
        if memo is not None:
            fields["memo"] = memo
        return self.update("papers", pid, **fields)
