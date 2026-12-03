from dataclasses import replace

from backend.config import Settings
from backend.services.clip_signal import ClipSignal


def test_clip_signal_degrades_when_models_missing(tmp_path):
    settings = replace(Settings.from_env(), data_dir=tmp_path)
    signal = ClipSignal(settings)
    assert signal.available is False
    assert signal.scores([1.0, 0.0], ["a", "b"]).tolist() == [0.0, 0.0]
    assert signal.status["available"] is False