"""Opt-in acceptance using existing weights; never downloads from CI/tests."""
import os
from pathlib import Path
import numpy as np
import pytest

from backend.config import Settings
from backend.repository.index_store import IndexStore
from tests.conftest import write_video, wait_job


@pytest.mark.skipif(not os.getenv("VIDSCOPE_TEST_OPENCLIP_WEIGHTS"), reason="real local OpenCLIP weights not explicitly selected")
def test_real_upload_encode_index_search_and_persistence(tmp_path):
    from backend.main import create_app
    from fastapi.testclient import TestClient
    weights = Path(os.environ["VIDSCOPE_TEST_OPENCLIP_WEIGHTS"]).resolve()
    assert weights.is_file(), "Provide existing weights; this test does not download them"
    settings = Settings(
        data_dir=tmp_path / "data", encoder_backend="openclip", openclip_weights=str(weights),
        device=os.getenv("VIDSCOPE_TEST_OPENCLIP_DEVICE", "cpu"), workers=1,
        job_poll_interval_s=.02, rate_upload_per_min=1000, log_level="ERROR",
        min_score=-1,  # Verifies mechanics, not semantic quality of a synthetic clip.
    )
    video = write_video(tmp_path / "synthetic_processing_check.mp4")
    with TestClient(create_app(settings)) as client:
        with video.open("rb") as handle:
            response = client.post("/api/videos", files={"file": (video.name, handle, "video/mp4")})
        assert response.status_code == 202, response.text
        uploaded = response.json()
        job = wait_job(client, uploaded["job_id"], timeout=120)
        assert job["status"] == "DONE", job
        assert job["result"]["frames"] == 8
        vid = uploaded["video_id"]
        assert client.get(f"/api/videos/{vid}").json()["status"] == "READY"
        assert client.get(f"/api/videos/{vid}/thumb/1").status_code == 200
        assert client.get(f"/api/videos/{vid}/stream").status_code == 200
        assert client.get("/health/ready").status_code == 200
        for mode in ("single", "two_stage"):
            result = client.get("/api/search", params={"q": "a colored circle on a plain background", "mode": mode})
            assert result.status_code == 200, result.text
            assert result.json()["results"][0]["video_id"] == vid
        with video.open("rb") as handle:
            duplicate = client.post("/api/videos", files={"file": (video.name, handle, "video/mp4")}).json()
        assert duplicate["deduplicated"] and duplicate["video_id"] == vid
        with np.load(settings.features_dir / f"{vid}.npz", allow_pickle=False) as cache:
            assert cache["frames"].shape == (8, 512) and cache["frames"].dtype == np.float32
            assert cache["video"].shape == (512,)
            np.testing.assert_allclose(np.linalg.norm(cache["frames"], axis=1), 1, atol=1e-5)
            np.testing.assert_allclose(np.linalg.norm(cache["video"]), 1, atol=1e-5)
    store = IndexStore(settings.index_dir, settings.index_bundle_path, settings.index_meta_path, settings.backups_dir)
    restored, reason = store.load()
    assert reason == "ok" and restored.video_ids == [vid]
    assert restored.model_version.startswith("openclip:ViT-B-32:")
    assert store.faiss_status == "ok"
