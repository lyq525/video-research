"""视频元数据仓储。"""

from __future__ import annotations

import json
from typing import Iterable

from ..domain.models import ConceptScore, Video, VideoStatus
from .db import Database, now_iso


def _to_video(row, concepts: Iterable[ConceptScore] = ()) -> Video:
    return Video(
        id=row["id"],
        title=row["title"],
        original_name=row["original_name"],
        rel_path=row["rel_path"],
        sha256=row["sha256"],
        size_bytes=row["size_bytes"],
        duration_s=row["duration_s"],
        width=row["width"],
        height=row["height"],
        fps=row["fps"],
        status=VideoStatus(row["status"]),
        label=row["label"] if "label" in row.keys() else "",
        manual_tags=json.loads(row["manual_tags"]) if "manual_tags" in row.keys() and row["manual_tags"] else [],
        text_status=row["text_status"] if "text_status" in row.keys() else "",
        error=row["error"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        ready_at=row["ready_at"],
        concepts=list(concepts),
    )


class VideoRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(
        self,
        *,
        video_id: str,
        title: str,
        original_name: str,
        rel_path: str,
        sha256: str,
        size_bytes: int,
        duration_s: float,
        width: int,
        height: int,
        fps: float,
        status: VideoStatus,
        label: str = "",
    ) -> Video:
        ts = now_iso()
        with self.db.session() as conn:
            conn.execute(
                """INSERT INTO videos
                (id, title, original_name, rel_path, sha256, size_bytes, duration_s, width, height, fps,
                 status, label, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    video_id, title, original_name, rel_path, sha256, size_bytes, duration_s,
                    width, height, fps, status.value, label, ts, ts,
                ),
            )
        return self.get(video_id)  # type: ignore[return-value]

    def update_status(self, video_id: str, status: VideoStatus, error: str = "") -> None:
        ts = now_iso()
        ready_at = ts if status == VideoStatus.READY else ""
        with self.db.session() as conn:
            conn.execute(
                "UPDATE videos SET status=?, error=?, updated_at=?, "
                "ready_at=CASE WHEN ?<>'' THEN ? ELSE ready_at END WHERE id=?",
                (status.value, error[:1000], ts, ready_at, ready_at, video_id),
            )

    def update_technical(
        self, video_id: str, *, duration_s: float, width: int, height: int, fps: float
    ) -> None:
        with self.db.session() as conn:
            conn.execute(
                "UPDATE videos SET duration_s=?, width=?, height=?, fps=?, updated_at=? WHERE id=?",
                (duration_s, width, height, fps, now_iso(), video_id),
            )

    def set_manual_tags(self, video_id: str, tags: Iterable[str]) -> None:
        cleaned = list(dict.fromkeys(tag for tag in tags if tag))
        with self.db.session() as conn:
            conn.execute(
                "UPDATE videos SET manual_tags=?, updated_at=? WHERE id=?",
                (json.dumps(cleaned, ensure_ascii=False), now_iso(), video_id),
            )

    def set_text_status(self, video_id: str, status: str) -> None:
        with self.db.session() as conn:
            conn.execute(
                "UPDATE videos SET text_status=?, updated_at=? WHERE id=?",
                (status[:32], now_iso(), video_id),
            )

    def set_concepts(self, video_id: str, concepts: Iterable[ConceptScore]) -> None:
        with self.db.session() as conn:
            conn.execute("DELETE FROM video_concepts WHERE video_id=?", (video_id,))
            conn.executemany(
                "INSERT INTO video_concepts(video_id, concept, score) VALUES(?,?,?)",
                [(video_id, c.concept, float(c.score)) for c in concepts],
            )

    def concepts(self, video_id: str, limit: int = 6) -> list[ConceptScore]:
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT concept, score FROM video_concepts WHERE video_id=? ORDER BY score DESC LIMIT ?",
                (video_id, limit),
            ).fetchall()
        return [ConceptScore(r["concept"], r["score"]) for r in rows]

    def get(self, video_id: str) -> Video | None:
        with self.db.session() as conn:
            row = conn.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()
            if row is None:
                return None
            concepts = conn.execute(
                "SELECT concept, score FROM video_concepts WHERE video_id=? ORDER BY score DESC LIMIT 6",
                (video_id,),
            ).fetchall()
        return _to_video(row, [ConceptScore(c["concept"], c["score"]) for c in concepts])

    def get_by_sha(self, sha256: str) -> Video | None:
        with self.db.session() as conn:
            row = conn.execute("SELECT * FROM videos WHERE sha256=?", (sha256,)).fetchone()
        return _to_video(row) if row else None

    def list(
        self,
        *,
        status: str | None = None,
        q: str | None = None,
        page: int = 1,
        page_size: int = 24,
    ) -> tuple[list[Video], int]:
        where: list[str] = []
        params: list[object] = []
        if status:
            where.append("status=?")
            params.append(status)
        if q:
            where.append("(title LIKE ? OR original_name LIKE ?)")
            params.extend([f"%{q}%", f"%{q}%"])
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        offset = max(0, (page - 1) * page_size)
        with self.db.session() as conn:
            total = conn.execute(f"SELECT COUNT(*) AS c FROM videos{clause}", params).fetchone()["c"]
            rows = conn.execute(
                f"SELECT * FROM videos{clause} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
            ids = [r["id"] for r in rows]
            concepts_map: dict[str, list[ConceptScore]] = {}
            if ids:
                placeholders = ",".join("?" for _ in ids)
                crows = conn.execute(
                    f"SELECT video_id, concept, score FROM video_concepts WHERE video_id IN ({placeholders}) "
                    "ORDER BY score DESC",
                    ids,
                ).fetchall()
                for c in crows:
                    bucket = concepts_map.setdefault(c["video_id"], [])
                    if len(bucket) < 6:
                        bucket.append(ConceptScore(c["concept"], c["score"]))
        return [_to_video(r, concepts_map.get(r["id"], [])) for r in rows], int(total)

    def all_ready(self) -> list[Video]:
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM videos WHERE status=? ORDER BY created_at", (VideoStatus.READY.value,)
            ).fetchall()
        return [_to_video(r) for r in rows]

    def ready_ids(self) -> list[str]:
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT id FROM videos WHERE status=? ORDER BY created_at", (VideoStatus.READY.value,)
            ).fetchall()
        return [r["id"] for r in rows]

    def delete(self, video_id: str) -> bool:
        with self.db.session() as conn:
            cur = conn.execute("DELETE FROM videos WHERE id=?", (video_id,))
        return cur.rowcount > 0

    def counts(self) -> dict[str, int]:
        with self.db.session() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS c FROM videos GROUP BY status").fetchall()
        out = {s.value: 0 for s in VideoStatus}
        for r in rows:
            out[r["status"]] = int(r["c"])
        out["total"] = sum(v for k, v in out.items() if k != "total")
        return out