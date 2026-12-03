import numpy as np

from backend.encoder.visual import VisualFeatureExtractor
from tests.conftest import write_video


def test_feature_shape_and_normalization(sample_video):
    extractor = VisualFeatureExtractor()
    frames, times, meta, images = extractor.extract_video(str(sample_video), 8)
    assert frames.shape == (8, extractor.dim)
    assert np.isfinite(frames).all()
    assert np.allclose(np.linalg.norm(frames, axis=1), 1.0, atol=1e-4)
    assert times.shape == (8,)
    assert times[0] <= times[-1]
    assert len(images) == 8
    assert meta["fps"] == 20


def test_extraction_is_deterministic(sample_video):
    extractor = VisualFeatureExtractor()
    a, _, _, _ = extractor.extract_video(str(sample_video), 6)
    b, _, _, _ = extractor.extract_video(str(sample_video), 6)
    assert np.allclose(a, b)


def test_frames_differ_across_scenes(tmp_path):
    from tests.conftest import write_video

    red = write_video(tmp_path / "red.mp4", color=(20, 20, 220))
    blue = write_video(tmp_path / "blue.mp4", color=(220, 60, 20))
    extractor = VisualFeatureExtractor()
    a, _, _, _ = extractor.extract_video(str(red), 4)
    b, _, _, _ = extractor.extract_video(str(blue), 4)
    assert float(np.mean(a @ b.T)) < 0.99


def test_motion_block_reacts_to_movement(tmp_path):
    from tests.conftest import write_video

    still = write_video(tmp_path / "still.mp4", moving=False)
    moving = write_video(tmp_path / "moving.mp4", moving=True)
    extractor = VisualFeatureExtractor()
    a, _, _, _ = extractor.extract_video(str(still), 4)
    b, _, _, _ = extractor.extract_video(str(moving), 4)
    # 运动块位于特征向量末尾 23 维
    assert float(np.mean(b[:, -23:])) > float(np.mean(a[:, -23:]))
