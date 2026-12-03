"""用户反馈仓储：闭环纠错，持续提升检索准确率（并且完全在本地学习）。"""

from __future__ import annotations

from ..repository.db import Database, now_iso


def normalize_query_key(query: str) -> str:
    return " ".join(query.lower().split())


class FeedbackRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(self, *, query: str, video_id: str, label: str, rank: int = 0) -> None:
        with self.db.session() as conn:
            conn.execute(
                "INSERT INTO feedback(query_key, query, video_id, label, rank, created_at) VALUES(?,?,?,?,?,?)",
                (
                    normalize_query_key(query), query, video_id, 1 if label == "relevant" else -1,
                    rank, now_iso(),
                ),
            )

    def for_query(self, query: str, limit: int = 50) -> list[dict]:
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT video_id, label, rank, created_at FROM feedback WHERE query_key=? "
                "ORDER BY id DESC LIMIT ?",
                (normalize_query_key(query), limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN label=1 THEN 1 ELSE 0 END),0) AS positive "
                "FROM feedback"
            ).fetchone()
        return {"total": int(row["total"]), "positive": int(row["positive"])}
