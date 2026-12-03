"""审计日志：谁在何时对哪个对象做了什么（安全性/防护性）。"""

from __future__ import annotations

from ..repository.db import Database, now_iso


class AuditRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def log(self, *, actor: str, action: str, target: str = "", detail: str = "") -> None:
        with self.db.session() as conn:
            conn.execute(
                "INSERT INTO audit(ts, actor, action, target, detail) VALUES(?,?,?,?,?)",
                (now_iso(), actor[:64], action[:64], target[:128], detail[:500]),
            )

    def recent(self, limit: int = 20) -> list[dict]:
        with self.db.session() as conn:
            rows = conn.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
