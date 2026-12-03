"""语义模型提供者：按文件修改时间热加载，训练完成后无需重启服务。"""

from __future__ import annotations

import logging
import threading

from ..config import Settings
from ..core.errors import ServiceUnavailableError
from ..encoder.model import LocalDualEncoder, ModelNotReadyError
from ..encoder.text import Lexicon

logger = logging.getLogger(__name__)


class ModelProvider:
    def __init__(self, settings: Settings, lexicon: Lexicon) -> None:
        self.settings = settings
        self.lexicon = lexicon
        self._encoder: LocalDualEncoder | None = None
        self._mtime: float = -1.0
        self._error: str = ""
        self._lock = threading.Lock()

    def get(self) -> LocalDualEncoder | None:
        path = self.settings.model_path
        try:
            mtime = path.stat().st_mtime
        except OSError:
            self._encoder = None
            self._error = "model_missing"
            return None
        with self._lock:
            if self._encoder is None or mtime > self._mtime:
                try:
                    self._encoder = LocalDualEncoder(
                        path, self.lexicon, temperature=self.settings.concept_temperature
                    )
                    self._mtime = mtime
                    self._error = ""
                    logger.info("semantic model loaded", extra={"event": "model_loaded"})
                except ModelNotReadyError as exc:
                    self._encoder = None
                    self._error = str(exc)
                except Exception as exc:  # 损坏的模型文件不应拖垮服务
                    self._encoder = None
                    self._error = f"{type(exc).__name__}: {exc}"
                    logger.exception("failed to load semantic model")
        return self._encoder

    def require(self) -> LocalDualEncoder:
        encoder = self.get()
        if encoder is None:
            raise ServiceUnavailableError(
                "语义模型尚未就绪",
                hint="请先运行 scripts/train_model.py 训练本地模型，然后重新建立索引",
                details={"reason": self._error},
            )
        return encoder

    @property
    def status(self) -> dict:
        # 健康检查也应触发一次加载，避免"模型存在但从未被访问"时误报未就绪
        self.get()
        return {
            "ready": self._encoder is not None,
            "error": self._error,
            "path": str(self.settings.model_path),
        }