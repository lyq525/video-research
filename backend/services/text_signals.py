"""OCR / ASR 文本信号适配器。

设计：
- 端口化：`VoskAsr` / `RapidOcr` 都可替换；缺失时返回 `unavailable`，不阻塞入库；
- 离线：模型文件放在 `data/models/`，运行时不出网；
- 资源上限：ASR 只处理前 `text_max_seconds`，OCR 只处理少量关键帧；
- 可测试性：返回纯数据（TextExtraction），可用假适配器替换。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..config import Settings

logger = logging.getLogger(__name__)


class NoAudioError(RuntimeError):
    """视频没有音轨（常见的静音素材）。"""



@dataclass
class TextSegment:
    start: float
    end: float
    text: str
    source: str = ""
    confidence: float = 1.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "start": round(float(self.start), 2),
            "end": round(float(self.end), 2),
            "text": self.text,
            "source": self.source,
            "confidence": round(float(self.confidence), 3),
        }


@dataclass
class TextExtraction:
    status: str  # ok / partial / unavailable / failed
    text: str = ""
    segments: list[TextSegment] = field(default_factory=list)
    error: str = ""
    provider: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "text": self.text,
            "segments": [item.as_dict() for item in self.segments],
            "error": self.error,
            "provider": self.provider,
        }


class VoskAsr:
    name = "vosk-small-cn"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model = None
        self._error = ""
        self._lock = __import__("threading").Lock()

    @property
    def available(self) -> bool:
        try:
            import vosk  # noqa: F401
        except Exception:
            return False
        return self.settings.asr_model_path.is_dir()

    def _load(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                import vosk

                vosk.SetLogLevel(-1)
                self._model = vosk.Model(str(self.settings.asr_model_path))
            except Exception as exc:
                self._error = f"{type(exc).__name__}: {exc}"
                logger.warning("vosk model load failed: %s", self._error)
                self._model = None
            return self._model

    def transcribe(self, video_path: Path) -> TextExtraction:
        if not self.settings.enable_asr:
            return TextExtraction("unavailable", provider=self.name, error="ASR disabled")
        if not self.available:
            return TextExtraction("unavailable", provider=self.name, error="vosk/model not installed")
        model = self._load()
        if model is None:
            return TextExtraction("unavailable", provider=self.name, error=self._error or "model load failed")
        try:
            import vosk

            try:
                wav_path = self._extract_audio(video_path)
            except NoAudioError as exc:
                return TextExtraction("unavailable", provider=self.name, error=str(exc))
            try:
                with wave.open(str(wav_path), "rb") as handle:
                    recognizer = vosk.KaldiRecognizer(model, handle.getframerate())
                    recognizer.SetWords(True)
                    segments: list[TextSegment] = []
                    while True:
                        data = handle.readframes(4000)
                        if not data:
                            break
                        if recognizer.AcceptWaveform(data):
                            payload = json.loads(recognizer.Result())
                            segment = self._segment(payload)
                            if segment:
                                segments.append(segment)
                    final_payload = json.loads(recognizer.FinalResult())
                    final_segment = self._segment(final_payload)
                    if final_segment:
                        segments.append(final_segment)
            finally:
                wav_path.unlink(missing_ok=True)
            text = " ".join(item.text for item in segments).strip()
            return TextExtraction("ok" if text else "partial", text=text, segments=segments, provider=self.name)
        except Exception as exc:
            logger.exception("asr failed")
            return TextExtraction("failed", provider=self.name, error=f"{type(exc).__name__}: {exc}")

    def _segment(self, payload: dict) -> TextSegment | None:
        words = payload.get("result") or []
        if words:
            text = "".join(item.get("word", "") for item in words).strip()
            if not text:
                return None
            return TextSegment(
                start=float(words[0].get("start", 0.0)),
                end=float(words[-1].get("end", 0.0)),
                text=text,
                source=self.name,
                confidence=float(np.mean([item.get("conf", 1.0) for item in words])),
            )
        text = (payload.get("text") or "").strip()
        return TextSegment(0.0, 0.0, text, self.name) if text else None

    def _extract_audio(self, video_path: Path) -> Path:
        ffmpeg = _ffmpeg_path()
        if not ffmpeg:
            raise RuntimeError("ffmpeg not available")
        handle, name = tempfile.mkstemp(suffix=".wav", dir=self.settings.data_dir / "tmp")
        os.close(handle)
        target = Path(name)
        command = [
            ffmpeg, "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000",
            "-t", str(self.settings.text_max_seconds), "-f", "wav", str(target),
        ]
        completed = subprocess.run(command, capture_output=True, timeout=120)
        if completed.returncode != 0 or not target.exists() or target.stat().st_size < 1024:
            target.unlink(missing_ok=True)
            stderr = completed.stderr.decode("utf-8", errors="ignore")
            if "does not contain any stream" in stderr or "Audio:" not in stderr:
                raise NoAudioError("no audio stream")
            raise RuntimeError("ffmpeg failed: " + stderr[-200:])
        return target


class RapidOcr:
    name = "rapidocr"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._engine = None
        self._error = ""
        self._lock = __import__("threading").Lock()

    @property
    def available(self) -> bool:
        try:
            import rapidocr_onnxruntime  # noqa: F401
        except Exception:
            return False
        return True

    def _load(self):
        if self._engine is not None:
            return self._engine
        with self._lock:
            if self._engine is not None:
                return self._engine
            try:
                from rapidocr_onnxruntime import RapidOCR

                self._engine = RapidOCR()
            except Exception as exc:
                self._error = f"{type(exc).__name__}: {exc}"
                logger.warning("rapidocr load failed: %s", self._error)
                self._engine = None
            return self._engine

    def read(self, frames: list[np.ndarray], times: list[float]) -> TextExtraction:
        if not self.settings.enable_ocr:
            return TextExtraction("unavailable", provider=self.name, error="OCR disabled")
        if not self.available:
            return TextExtraction("unavailable", provider=self.name, error="rapidocr not installed")
        engine = self._load()
        if engine is None:
            return TextExtraction("unavailable", provider=self.name, error=self._error or "engine load failed")
        segments: list[TextSegment] = []
        try:
            for frame, timestamp in zip(frames, times):
                result, _ = engine(frame)
                if not result:
                    continue
                texts = []
                confidence = []
                for item in result:
                    try:
                        text = str(item[1]).strip()
                        score = float(item[2])
                    except (IndexError, TypeError, ValueError):
                        continue
                    if text and score >= 0.45:
                        texts.append(text)
                        confidence.append(score)
                if texts:
                    segments.append(
                        TextSegment(
                            start=float(timestamp),
                            end=float(timestamp) + 0.5,
                            text=" ".join(texts),
                            source=self.name,
                            confidence=float(np.mean(confidence)),
                        )
                    )
            text = " ".join(item.text for item in segments).strip()
            return TextExtraction("ok" if text else "partial", text=text, segments=segments, provider=self.name)
        except Exception as exc:
            logger.exception("ocr failed")
            return TextExtraction("failed", provider=self.name, error=f"{type(exc).__name__}: {exc}")


def _ffmpeg_path() -> str | None:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")