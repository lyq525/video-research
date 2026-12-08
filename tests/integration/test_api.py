import io

import pytest

from tests.conftest import wait_job, write_video


def test_health_live(client):
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_ready_is_503_without_model(client):
    response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["ready"] is False
    assert body["checks"]["model"]["ok"] is False


def test_concepts_endpoint(client):
    response = client.get("/api/system/concepts")
    assert response.status_code == 200
    items = response.json()
    assert len(items) > 20
    assert {"id", "label_zh", "label_en", "aliases", "parents"} <= set(items[0])


def test_security_headers(client):
    response = client.get("/")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-frame-options"] == "DENY"


def test_ui_pages_render(client):
    for path in ("/", "/library", "/system"):
        response = client.get(path)
        assert response.status_code in (200, 503)
        assert "text/html" in response.headers["content-type"]
        assert "VidScope" in response.text


def test_upload_rejects_unknown_extension(client):
    response = client.post("/api/videos", files={"file": ("evil.exe", b"MZ...", "application/octet-stream")})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsafe_media"


def test_upload_rejects_wrong_magic(client):
    response = client.post("/api/videos", files={"file": ("fake.mp4", b"not a video at all", "video/mp4")})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsafe_media"


def test_upload_pipeline_and_library(client, tmp_path):
    video = write_video(tmp_path / "clip.mp4")
    with video.open("rb") as handle:
        response = client.post("/api/videos", files={"file": ("clip.mp4", handle, "video/mp4")})
    assert response.status_code == 202
    payload = response.json()
    job = wait_job(client, payload["job_id"])
    assert job["status"] == "DONE", job
    assert job["result"]["frames"] == 16

    detail = client.get(f"/api/videos/{payload['video_id']}").json()
    assert detail["status"] == "READY"
    assert detail["duration_s"] > 0

    assert client.get(f"/api/videos/{payload['video_id']}/thumb/1").status_code == 200
    assert client.get(f"/api/videos/{payload['video_id']}/stream").status_code == 200
    assert client.get("/api/videos").json()["total"] == 1


def test_duplicate_upload_is_deduplicated(client, tmp_path):
    video = write_video(tmp_path / "same.mp4")
    with video.open("rb") as handle:
        first = client.post("/api/videos", files={"file": ("same.mp4", handle, "video/mp4")}).json()
    wait_job(client, first["job_id"])
    with video.open("rb") as handle:
        second = client.post("/api/videos", files={"file": ("same.mp4", handle, "video/mp4")}).json()
    assert second["deduplicated"] is True
    assert second["video_id"] == first["video_id"]


def test_search_without_model_returns_503(client):
    response = client.get("/api/search", params={"q": "a dog"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"


def test_search_validates_query(client):
    assert client.get("/api/search", params={"q": ""}).status_code == 422
    assert client.get("/api/search", params={"q": "x" * 500}).status_code == 422


def test_search_forwards_optional_retrieval_controls(client, monkeypatch):
    from backend.domain.models import SearchOutcome

    observed = {}
    def fake_search(query, **kwargs):
        observed.update(kwargs)
        return SearchOutcome(query, query, [], 0, 0, "single", kwargs["alpha"], "test", False, ())
    monkeypatch.setattr(client.app.state.container.retrieval, "search", fake_search)
    response = client.get("/api/search", params={"q": "a dog", "k": 3, "candidate_k": 2,
                                               "rerank": "false", "pure": "true", "alpha": 0})
    assert response.status_code == 200
    assert observed == {"k": 3, "candidate_k": 2, "mode": "two_stage", "rerank": False,
                        "pure": True, "alpha": 0}
    assert response.json()["results"] == []


@pytest.mark.parametrize("params", [{"candidate_k": 0}, {"candidate_k": 100001},
                                    {"alpha": -0.1}, {"alpha": 1.1}, {"k": 0}])
def test_search_rejects_invalid_retrieval_controls(client, params):
    assert client.get("/api/search", params={"q": "a dog", **params}).status_code == 422


def test_missing_video_paths(client):
    assert client.get("/api/videos/vid_not_exist").status_code == 404
    assert client.get("/api/videos/../../etc/passwd").status_code == 404
    assert client.get("/api/videos/vid_not_exist/thumb/0").status_code == 404


def test_jobs_endpoints(client, tmp_path):
    video = write_video(tmp_path / "job.mp4")
    with video.open("rb") as handle:
        upload = client.post("/api/videos", files={"file": ("job.mp4", handle, "video/mp4")}).json()
    wait_job(client, upload["job_id"])
    jobs = client.get("/api/jobs").json()["items"]
    assert any(item["id"] == upload["job_id"] for item in jobs)
    assert client.get(f"/api/jobs/{upload['job_id']}").status_code == 200
    assert client.get("/api/jobs/job_missing").status_code == 404


def test_delete_removes_video(client, tmp_path):
    video = write_video(tmp_path / "del.mp4")
    with video.open("rb") as handle:
        upload = client.post("/api/videos", files={"file": ("del.mp4", handle, "video/mp4")}).json()
    wait_job(client, upload["job_id"])
    assert client.delete(f"/api/videos/{upload['video_id']}").status_code == 200
    assert client.get(f"/api/videos/{upload['video_id']}").status_code == 404
    assert client.get("/api/videos").json()["total"] == 0

def test_manual_tags_update_and_clear(client, tmp_path):
    video = write_video(tmp_path / "tag.mp4")
    with video.open("rb") as handle:
        upload = client.post("/api/videos", files={"file": ("tag.mp4", handle, "video/mp4")}).json()
    wait_job(client, upload["job_id"])
    video_id = upload["video_id"]

    response = client.put(f"/api/videos/{video_id}/tags", json={"concepts": ["badminton", "sport"]})
    assert response.status_code == 200
    assert set(response.json()["manual_tags"]) == {"badminton", "sport"}

    detail = client.get(f"/api/videos/{video_id}").json()
    assert set(detail["manual_tags"]) == {"badminton", "sport"}

    bad = client.put(f"/api/videos/{video_id}/tags", json={"concepts": ["not_a_concept"]})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "validation_error"

    cleared = client.put(f"/api/videos/{video_id}/tags", json={"concepts": []})
    assert cleared.status_code == 200
    assert cleared.json()["manual_tags"] == []

def test_similar_endpoint_missing_video(client):
    assert client.get("/api/videos/vid_missing/similar").status_code == 404


def test_similar_endpoint_without_model_is_503(client, tmp_path):
    video = write_video(tmp_path / "sim.mp4")
    with video.open("rb") as handle:
        upload = client.post("/api/videos", files={"file": ("sim.mp4", handle, "video/mp4")}).json()
    wait_job(client, upload["job_id"])
    response = client.get(f"/api/videos/{upload['video_id']}/similar")
    assert response.status_code == 503
