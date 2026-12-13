from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import hashlib
import sys
import threading

import numpy as np
import pytest

from backend.config import Settings
from backend.core.errors import ServiceUnavailableError
from backend.domain.models import QueryEncoding
from backend.encoder.translation import LocalQueryTranslator, PreparedQuery, verify_model
from backend.encoder import translation
from scripts import prepare_translation


@pytest.mark.parametrize("text", ["a cat grooming itself", "A red bus on Route 52", "sunset over a lake"])
def test_english_bypasses_missing_models_and_optional_dependencies(tmp_path, monkeypatch, text):
    adapter = LocalQueryTranslator(Settings(data_dir=tmp_path))
    monkeypatch.setitem(sys.modules, "ctranslate2", None)
    monkeypatch.setitem(sys.modules, "sentencepiece", None)
    assert adapter.prepare("  " + text + "  ") == PreparedQuery(text)


@pytest.mark.parametrize("text", ["猫在舔毛", "繁體中文的貓", "一辆red bus在城市行驶", "\U00020000"])
def test_han_queries_fail_clearly_without_silent_english_fallback(tmp_path, text):
    adapter = LocalQueryTranslator(Settings(data_dir=tmp_path))
    with pytest.raises(ServiceUnavailableError, match="中译英") as error:
        adapter.prepare(text)
    assert "prepare_translation" in error.value.hint
    assert adapter.prepare("a bus").text == "a bus"


def fake_adapter(tmp_path, monkeypatch, output="A cat is grooming itself."):
    adapter = LocalQueryTranslator(Settings(data_dir=tmp_path))
    calls = []
    class Pieces:
        def encode(self, text, out_type):
            calls.append(text)
            return ["▁猫"]
        def decode(self, tokens):
            return output
    def batch(tokens, **options):
        assert tokens == [["▁猫", "</s>"]]
        assert options["beam_size"] == 4
        return [SimpleNamespace(hypotheses=[["▁A", "▁cat"]])]
    def load(version):
        adapter._source = adapter._target = Pieces()
        adapter._translator = SimpleNamespace(translate_batch=batch)
    monkeypatch.setattr(adapter, "_load", load)
    return adapter, calls


def test_parallel_comparison_reuses_translation_and_preserves_input(tmp_path, monkeypatch):
    adapter, calls = fake_adapter(tmp_path, monkeypatch)
    with ThreadPoolExecutor(2) as pool:
        values = list(pool.map(adapter.prepare, ["猫在舔毛", "猫在舔毛"]))
    assert calls == ["猫在舔毛。"]
    assert values == [PreparedQuery("A cat is grooming itself.", True)] * 2


@pytest.mark.parametrize("output", ["", "   ", "猫在舔毛"])
def test_invalid_translation_is_not_sent_to_openclip(tmp_path, monkeypatch, output):
    adapter, _ = fake_adapter(tmp_path, monkeypatch, output)
    with pytest.raises(ServiceUnavailableError):
        adapter.prepare("猫在舔毛")


def test_disabled_translation_does_not_disable_english(tmp_path):
    adapter = LocalQueryTranslator(Settings(data_dir=tmp_path, query_translation="none"))
    assert adapter.prepare("a cat") == PreparedQuery("a cat")
    with pytest.raises(ServiceUnavailableError, match="启用"):
        adapter.prepare("一只猫")


def test_visual_terminology_preserves_action_and_sentence_boundaries():
    assert translation.translation_input("夜晚的城市车流") == "夜晚的城市车流。"
    assert translation.translation_input("一个人在投篮") == "一个人在 shooting a basketball。"
    assert translation.translation_input("一个人在篮球投篮。") == "一个人在 shooting a basketball 。"
    assert translation.translation_input("火车进站！") == "火车进站！"


def test_query_version_changes_when_artifacts_are_installed(tmp_path):
    settings = Settings(data_dir=tmp_path)
    adapter = LocalQueryTranslator(settings)
    before = adapter.version
    settings.translation_path.mkdir(parents=True)
    (settings.translation_path / "model.bin").write_bytes(b"fixture")
    assert before != adapter.version


def test_search_cache_uses_query_model_version_and_exposes_translated_text():
    from backend.api.search import _to_schema
    from backend.repository.index_store import IndexBundle
    from backend.services.retrieval import RetrievalService
    vector = np.eye(1, 512, dtype=np.float32)[0]
    bundle = IndexBundle(["cat-video"], vector[None], vector[None, None], np.array([[1.5]]), [],
                         model_version="visual-v1", version="index-v1")
    calls = []
    def encode(query):
        calls.append(query)
        return QueryEncoding(vector, (), (), "openclip", encoded_text="A cat is grooming itself.")
    encoder = SimpleNamespace(name="openclip", concept_ids=[], meta=SimpleNamespace(version="visual-v1"),
                              query_version="translator-v1", encode_query=encode)
    video = SimpleNamespace(id="cat-video", title="cat", duration_s=5, manual_tags=[])
    service = RetrievalService(Settings(enable_faiss=False), SimpleNamespace(all_ready=lambda: [video]),
        None, SimpleNamespace(ensure_loaded=lambda: bundle), SimpleNamespace(require=lambda: encoder),
        SimpleNamespace(label=str))
    first = service.search("猫在舔毛")
    assert first.query == "猫在舔毛" and first.normalized_query == "猫在舔毛"
    assert _to_schema(first).retrieval_query == "A cat is grooming itself."
    assert service.search("猫在舔毛").cached and len(calls) == 1
    encoder.query_version = "translator-v2"
    assert not service.search("猫在舔毛").cached and len(calls) == 2
    assert bundle.model_version == "visual-v1"


def test_local_loader_uses_cpu_int8_and_no_hub_api(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path)
    seen = {}
    monkeypatch.setattr(translation, "verify_model", lambda path: seen.update(verified=path))
    def create(path, **options):
        seen.update(path=path, **options)
        return object()
    monkeypatch.setitem(sys.modules, "ctranslate2", SimpleNamespace(Translator=create))
    monkeypatch.setitem(sys.modules, "sentencepiece", SimpleNamespace(
        SentencePieceProcessor=lambda **kw: SimpleNamespace(**kw)))
    adapter = LocalQueryTranslator(settings)
    adapter._load(adapter.version)
    assert seen["verified"] == settings.translation_path
    assert seen["device"] == "cpu" and seen["compute_type"] == "int8"
    assert adapter._source.model_file.endswith("source.spm")
    assert adapter._target.model_file.endswith("target.spm")


def test_openclip_encodes_translated_text_without_changing_visual_version(tmp_path, monkeypatch):
    from backend.encoder.openclip import OpenClipEncoder
    torch = pytest.importorskip("torch")
    adapter, _ = fake_adapter(tmp_path, monkeypatch)
    seen = []
    encoder = object.__new__(OpenClipEncoder)
    encoder.version = "visual-weights-v1"
    encoder.torch, encoder.device, encoder._lock = torch, "cpu", threading.Lock()
    encoder.query_translator = adapter
    def tokenize(texts):
        seen.extend(texts)
        return torch.ones((1, 77), dtype=torch.long)
    encoder.tokenizer = tokenize
    encoder.model = SimpleNamespace(encode_text=lambda _: torch.ones((1, 512)))
    result = encoder.encode_query("猫在舔毛")
    assert seen == ["A cat is grooming itself."]
    assert result.encoded_text == seen[0] and result.notes
    assert result.vector.dtype == np.float32 and np.linalg.norm(result.vector) == pytest.approx(1)
    assert encoder.version == "visual-weights-v1"


def test_preparation_is_explicit_atomic_and_preserves_existing_bad_files(tmp_path, monkeypatch):
    contents = b"tiny non-executable model fixture"
    manifest = {"model.bin": (len(contents), hashlib.sha256(contents).hexdigest())}
    monkeypatch.setattr(translation, "FILES", manifest)
    monkeypatch.setattr(prepare_translation, "FILES", manifest)
    destination = tmp_path / "model"
    def download(path, name, size):
        path.write_bytes(contents)
    monkeypatch.setattr(prepare_translation, "download_file", download)
    with pytest.raises(FileNotFoundError):
        prepare_translation.prepare(destination)
    assert not destination.exists()
    assert prepare_translation.prepare(destination, download=True)["verified"]
    verify_model(destination)
    (destination / "model.bin").write_bytes(b"user file")
    with pytest.raises(ValueError):
        prepare_translation.prepare(destination, download=True)
    assert (destination / "model.bin").read_bytes() == b"user file"
    assert list(tmp_path.iterdir()) == [destination]


def test_preparation_does_not_publish_partial_or_corrupted_model(tmp_path, monkeypatch):
    monkeypatch.setattr(prepare_translation, "download_file", lambda path, *args: path.write_bytes(b"bad"))
    destination = tmp_path / "model"
    with pytest.raises(ValueError):
        prepare_translation.prepare(destination, download=True)
    assert not destination.exists() and not list(tmp_path.iterdir())
