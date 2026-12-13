"""Local Chinese query translation. Imports and inference never download files.

This changes only query text, preserving the existing LAION image/text space.
The pinned OPUS-MT conversion uses CTranslate2 CPU inference and SentencePiece;
it does not load a PyTorch pickle checkpoint or require Transformers.
"""
from __future__ import annotations

import hashlib
import importlib.util
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from ..core.cache import TTLCache
from ..core.errors import ServiceUnavailableError, ValidationError

REPOSITORY = "gaudi/opus-mt-zh-en-ctranslate2"
REVISION = "05d8fc158397bae0c65b8d46c858b6c18e094c12"
UPSTREAM = "Helsinki-NLP/opus-mt-zh-en"
# (size, SHA256), including the tokenizer and vocabulary, not just weights.
FILES = {
    "config.json": (215, "ce02c0c0d02f285d2ff34c80b0867ccb5c4a3b250a275e6d1d2884f5499a6e46"),
    "model.bin": (155502615, "a188bc45bce24635a1eb0cc42ad0b43afdad806b86af9beb3065bba11f3b212c"),
    "shared_vocabulary.json": (1303998, "acbf13516c56af2bb78ebdb770c2e4648fd8232ddd17af75298119cbfa7ee33d"),
    "source.spm": (804677, "e27a3a1b539f4959ec72ea60e453f49156289f95d4e6000b29332efc45616203"),
    "target.spm": (806530, "6a881f4717cd7265f53fea54fd3dc689c767c05338fac7a4590f3088cb2d7855"),
}
HAN = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002fa1f\U00030000-\U000323af]")
PREPARE_HINT = "在项目环境运行 python -m scripts.prepare_translation --download；英文查询仍可使用"
# Vetted sports terminology: the subtitle-trained MT model otherwise renders
# 投篮 as "in the basket". These are text substitutions, never video ID rules.
VISUAL_TERMS = {"篮球投篮": "shooting a basketball", "投篮": "shooting a basketball",
                "扣篮": "dunking a basketball"}


def translation_input(text):
    for term, english in VISUAL_TERMS.items():
        text = text.replace(term, " " + english + " ")
    text = " ".join(text.split())
    # Short search fragments without punctuation can trigger subtitle/lyric
    # continuations in OPUS-MT. A sentence terminator reduces that ambiguity.
    return text if text.endswith(("。", ".", "！", "!", "？", "?", "…")) else text + "。"


def verify_model(path: Path) -> None:
    for name, (size, checksum) in FILES.items():
        file = path / name
        if not file.is_file() or file.stat().st_size != size:
            raise ValueError(f"翻译模型文件缺失或大小不符：{name}")
        digest = hashlib.sha256()
        with file.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != checksum:
            raise ValueError(f"翻译模型文件校验失败：{name}")


@dataclass(frozen=True)
class PreparedQuery:
    text: str
    translated: bool = False


class LocalQueryTranslator:
    def __init__(self, settings):
        self.backend = settings.query_translation
        self.path = settings.translation_path
        self._lock = threading.Lock()
        self._translator = self._source = self._target = None
        self._loaded_version = ""
        self._error = ""
        self._cache = TTLCache(settings.query_cache_size, settings.query_cache_ttl_s)

    @property
    def version(self):
        # Installing/replacing local artifacts changes query cache keys, without
        # changing the image encoder version or requiring video reprocessing.
        stamps = []
        for name in FILES:
            try:
                stat = (self.path / name).stat()
                stamps.append((name, stat.st_size, stat.st_mtime_ns))
            except OSError:
                stamps.append((name, None))
        stamp = hashlib.sha256(repr((str(self.path.resolve()), stamps)).encode()).hexdigest()[:16]
        return f"query-translation-v2:{self.backend}:{REVISION}:{stamp}"

    def info(self):
        present = all((self.path / name).is_file() and (self.path / name).stat().st_size == size
                      for name, (size, _) in FILES.items())
        dependencies = all(importlib.util.find_spec(name) is not None
                           for name in ("ctranslate2", "sentencepiece"))
        return {"backend": self.backend, "model": UPSTREAM, "revision": REVISION,
                "device": "cpu", "compute_type": "int8", "local_files_present": present,
                "dependencies_present": dependencies,
                "ready": self.backend == "opus-mt" and present and dependencies and not self._error,
                "loaded": self._translator is not None, "error": self._error,
                "model_bytes": sum(size for size, _ in FILES.values()) if present else 0}

    def _load(self, version):
        if self._translator is not None and version == self._loaded_version:
            return
        verify_model(self.path)
        import ctranslate2
        import sentencepiece
        source = sentencepiece.SentencePieceProcessor(model_file=str(self.path / "source.spm"))
        target = sentencepiece.SentencePieceProcessor(model_file=str(self.path / "target.spm"))
        translator = ctranslate2.Translator(str(self.path), device="cpu", compute_type="int8",
                                          inter_threads=1, intra_threads=4)
        self._source, self._target, self._translator = source, target, translator
        self._loaded_version = version
        self._cache.clear()

    def prepare(self, text: str) -> PreparedQuery:
        text = " ".join(text.split())
        if not HAN.search(text):
            return PreparedQuery(text)
        if self.backend != "opus-mt":
            raise ServiceUnavailableError("中文查询需要启用本地翻译", hint=PREPARE_HINT)
        # One lock covers lazy loading, tokenizer state and cache misses, so
        # simultaneous single/two-stage comparisons translate only once.
        with self._lock:
            version = self.version
            try:
                self._load(version)
                cached = self._cache.get(text)
                if cached is not None:
                    return PreparedQuery(cached, True)
                # This checkpoint was converted from Transformers, which does
                # not implicitly append Marian's required source EOS token.
                tokens = self._source.encode(translation_input(text), out_type=str) + ["</s>"]
                if len(tokens) > 512:
                    raise ValidationError("中文分词后过长，请精简描述")
                results = self._translator.translate_batch([tokens], beam_size=4,
                    max_input_length=512, max_decoding_length=256)
                translated = self._target.decode(results[0].hypotheses[0]).strip()
                if not translated or not re.search("[a-zA-Z]", translated):
                    raise ValueError("翻译结果为空或未生成英文")
                self._error = ""
                self._cache.set(text, translated)
                return PreparedQuery(translated, True)
            except ValidationError:
                raise
            except (ImportError, OSError, RuntimeError, ValueError, IndexError) as exc:
                self._error = type(exc).__name__
                raise ServiceUnavailableError("本地中译英模型未就绪或翻译失败", hint=PREPARE_HINT) from exc
