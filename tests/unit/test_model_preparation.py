import hashlib
import io
import pytest
from scripts import prepare_openclip as setup


class Response(io.BytesIO):
    status = 206
    def __init__(self, payload, start, end, total):
        super().__init__(payload)
        self.headers = {"Content-Range": f"bytes {start}-{end}/{total}"}


@pytest.fixture
def checkpoint(monkeypatch):
    payload = b"small synthetic checkpoint used only for downloader tests"
    monkeypatch.setattr(setup, "EXPECTED_BYTES", len(payload))
    monkeypatch.setattr(setup, "EXPECTED_SHA256", hashlib.sha256(payload).hexdigest())
    return payload


def test_preparation_never_downloads_without_explicit_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(setup.urllib.request, "urlopen", lambda *a, **k: pytest.fail("unexpected network access"))
    with pytest.raises(FileNotFoundError): setup.prepare(tmp_path / "weights.safetensors")


def test_existing_checkpoint_is_verified_and_invalid_file_preserved(tmp_path, checkpoint):
    path = tmp_path / "weights.safetensors"
    path.write_bytes(checkpoint)
    assert setup.prepare(path)["sha256"] == hashlib.sha256(checkpoint).hexdigest()
    path.write_bytes(b"x" * len(checkpoint))
    with pytest.raises(ValueError, match="SHA256"): setup.prepare(path, download=True)
    assert path.read_bytes() == b"x" * len(checkpoint)


def test_download_is_verified_before_publishing(tmp_path, monkeypatch, checkpoint):
    path = tmp_path / "weights.safetensors"
    monkeypatch.setattr(setup.urllib.request, "urlopen", lambda *a, **k: Response(checkpoint, 0, len(checkpoint)-1, len(checkpoint)))
    setup.prepare(path, download=True)
    assert path.read_bytes() == checkpoint
    assert path.with_suffix(".source.json").is_file()
    assert not list(tmp_path.glob("*.part"))


def test_bad_download_never_publishes_checkpoint(tmp_path, monkeypatch, checkpoint):
    path = tmp_path / "weights.safetensors"
    monkeypatch.setattr(setup.urllib.request, "urlopen", lambda *a, **k: Response(b"x" * len(checkpoint), 0, len(checkpoint)-1, len(checkpoint)))
    with pytest.raises(ValueError, match="SHA256"): setup.prepare(path, download=True)
    assert not path.exists() and not list(tmp_path.glob("*.part"))


def test_truncated_response_resumes_from_last_written_byte(tmp_path, monkeypatch, checkpoint):
    positions = []
    def respond(request, **kwargs):
        start = int(request.get_header("Range").split("=")[1].split("-")[0])
        positions.append(start)
        content = checkpoint[:10] if start == 0 else checkpoint[start:]
        return Response(content, start, len(checkpoint)-1, len(checkpoint))
    monkeypatch.setattr(setup.urllib.request, "urlopen", respond)
    path = tmp_path / "weights.safetensors"
    setup.prepare(path, download=True)
    assert positions == [0, 10] and path.read_bytes() == checkpoint
