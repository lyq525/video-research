"""SQLite 访问层。

为什么是 SQLite：
- 可部署性：零外部服务、单文件、可直接打包/备份；
- 可用性：WAL 模式支持读写并发，进程崩溃后可恢复；
- 可测试性：临时文件即可构造完全隔离的数据库。
"""

from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_VERSION = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    original_name TEXT NOT NULL,
    rel_path      TEXT NOT NULL,
    sha256        TEXT NOT NULL UNIQUE,
    size_bytes    INTEGER NOT NULL DEFAULT 0,
    duration_s    REAL NOT NULL DEFAULT 0,
    width         INTEGER NOT NULL DEFAULT 0,
    height        INTEGER NOT NULL DEFAULT 0,
    fps           REAL NOT NULL DEFAULT 0,
    status        TEXT NOT NULL,
    label         TEXT NOT NULL DEFAULT '',
    manual_tags   TEXT NOT NULL DEFAULT '',
    text_status   TEXT NOT NULL DEFAULT '',
    error         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    ready_at      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_videos_status ON videos(status);
CREATE INDEX IF NOT EXISTS idx_videos_created ON videos(created_at DESC);

CREATE TABLE IF NOT EXISTS video_concepts (
    video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    concept  TEXT NOT NULL,
    score    REAL NOT NULL,
    PRIMARY KEY (video_id, concept)
);

CREATE TABLE IF NOT EXISTS jobs (
    id           TEXT PRIMARY KEY,
    kind         TEXT NOT NULL,
    video_id     TEXT,
    status       TEXT NOT NULL,
    progress     REAL NOT NULL DEFAULT 0,
    attempts     INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    error        TEXT NOT NULL DEFAULT '',
    payload      TEXT NOT NULL DEFAULT '{}',
    result       TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    started_at   TEXT NOT NULL DEFAULT '',
    finished_at  TEXT NOT NULL DEFAULT '',
    heartbeat_at TEXT NOT NULL DEFAULT '',
    next_run_at  REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, next_run_at);
CREATE INDEX IF NOT EXISTS idx_jobs_video ON jobs(video_id);

CREATE TABLE IF NOT EXISTS feedback (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    query_key  TEXT NOT NULL,
    query      TEXT NOT NULL,
    video_id   TEXT NOT NULL,
    label      INTEGER NOT NULL,
    rank       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_query ON feedback(query_key);

CREATE TABLE IF NOT EXISTS audit (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    actor      TEXT NOT NULL,
    action     TEXT NOT NULL,
    target     TEXT NOT NULL DEFAULT '',
    detail     TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS query_stats (
    query_key TEXT PRIMARY KEY,
    query     TEXT NOT NULL,
    hits      INTEGER NOT NULL DEFAULT 0,
    last_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Database:
    """轻量连接工厂。

    每个线程/请求独立连接（SQLite 打开成本极低），避免跨线程共享连接的隐患。
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_lock = threading.Lock()
        self._initialized = False

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30.0, check_same_thread=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def initialize(self) -> None:
        """幂等初始化：建表 + 写入 schema 版本。"""
        self.initialize_light()

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        self.initialize_light()
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize_light(self) -> None:
        """确保表存在（initialize 内部也会调用，避免递归）。"""
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            conn = self.connect()
            try:
                conn.executescript(_SCHEMA)
                columns = {item["name"] for item in conn.execute("PRAGMA table_info(videos)").fetchall()}
                if "manual_tags" not in columns:
                    conn.execute("ALTER TABLE videos ADD COLUMN manual_tags TEXT NOT NULL DEFAULT ''")
                if "text_status" not in columns:
                    conn.execute("ALTER TABLE videos ADD COLUMN text_status TEXT NOT NULL DEFAULT ''")
                row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
                if row is None:
                    conn.execute(
                        "INSERT INTO meta(key, value) VALUES('schema_version', ?)",
                        (str(SCHEMA_VERSION),),
                    )
                else:
                    conn.execute(
                        "UPDATE meta SET value=? WHERE key='schema_version'", (str(SCHEMA_VERSION),)
                    )
                conn.commit()
            finally:
                conn.close()
            self._initialized = True

    # ---- meta 键值 ----
    def get_meta(self, key: str, default: str = "") -> str:
        with self.session() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.session() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def healthy(self) -> bool:
        try:
            with self.session() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def row_to_dict(row: sqlite3.Row | None) -> dict:
    return dict(row) if row is not None else {}