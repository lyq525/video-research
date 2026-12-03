"""Chinese-CLIP（ONNX）编码器：图像/文本向量 + 可选检索信号。

约束：
- 不引入 PyTorch：只用 onnxruntime + 本地词表；
- 懒加载：模型缺失/加载失败时 available=False，检索自动跳过；
- 离线：模型文件在 data/models；
- 预计算：视频向量由 scripts/build_clip_index.py 离线生成，查询只做文本编码 + 矩阵乘。
"""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path

import cv2
import numpy as np

from ..config import Settings

logger = logging.getLogger(__name__)

CLIP_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
CLIP_STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
_CJK = re.compile(r"[\u3400-\u9fff]")
_PUNCT = set("，。！？；：、“”‘’（）《》【】…—·,.!?;:\"'()[]{}<>/\\|@#$%^&*+=~`")


class SimpleBertTokenizer:
    """足够用的 BERT WordPiece 分词器（中文按字、英文按词）。

    不依赖 transformers；词表来自 Chinese-CLIP 的 vocab.txt。
    """

    def __init__(self, vocab_path: Path, max_length: int = 52) -> None:
        self.max_length = max_length
        self.vocab: dict[str, int] = {}
        for index, line in enumerate(vocab_path.read_text(encoding="utf-8").splitlines()):
            self.vocab[line.strip()] = index
        self.cls_id = self.vocab.get("[CLS]", 101)
        self.sep_id = self.vocab.get("[SEP]", 102)
        self.pad_id = self.vocab.get("[PAD]", 0)
        self.unk_id = self.vocab.get("[UNK]", 100)

    def encode(self, text: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        tokens: list[str] = []
        buffer = ""
        for char in text.strip().lower():
            if _CJK.match(char):
                if buffer:
                    tokens.extend(self._wordpiece(buffer))
                    buffer = ""
                tokens.append(char)
            elif char in _PUNCT:
                if buffer:
                    tokens.extend(self._wordpiece(buffer))
                    buffer = ""
                tokens.append(char)
            elif char.isspace():
                if buffer:
                    tokens.extend(self._wordpiece(buffer))
                    buffer = ""
            else:
                buffer += char
        if buffer:
            tokens.extend(self._wordpiece(buffer))
        ids = [self.cls_id] + [self.vocab.get(token, self.unk_id) for token in tokens] + [self.sep_id]
        ids = ids[: self.max_length]
        mask = [1] * len(ids)
        while len(ids) < self.max_length:
            ids.append(self.pad_id)
            mask.append(0)
        return (
            np.asarray([ids], dtype=np.int64),
            np.asarray([mask], dtype=np.int64),
            np.zeros((1, self.max_length), dtype=np.int64),
        )

    def _wordpiece(self, word: str) -> list[str]:
        if not word:
            return []
        if word in self.vocab:
            return [word]
        pieces: list[str] = []
        start = 0
        while start < len(word):
            end = len(word)
            found = None
            while start < end:
                piece = word[start:end]
                if start > 0:
                    piece = "##" + piece
                if piece in self.vocab:
                    found = piece
                    break
                end -= 1
            if found is None:
                return [word]
            pieces.append(found)
            start = end
        return pieces


class ChineseClipEncoder:
    name = "chinese-clip-vit-b16-onnx"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._vision = None
        self._text = None
        self._tokenizer = None
        self._error = ""
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return self.settings.clip_vision_model.exists() and self.settings.clip_vocab.exists()

    @property
    def text_available(self) -> bool:
        return self.settings.clip_text_model.exists() and self.settings.clip_vocab.exists()

    @property
    def error(self) -> str:
        return self._error

    def _load_vision(self) -> bool:
        if self._vision is not None:
            return True
        with self._lock:
            if self._vision is not None:
                return True
            try:
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = 8
                self._vision = ort.InferenceSession(
                    str(self.settings.clip_vision_model), sess_options=options, providers=["CPUExecutionProvider"]
                )
                logger.info("chinese-clip vision onnx loaded")
                return True
            except Exception as exc:
                self._error = type(exc).__name__ + ": " + str(exc)
                logger.exception("failed to load chinese-clip vision")
                self._vision = None
                return False

    def _load_text(self) -> bool:
        if self._text is not None and self._tokenizer is not None:
            return True
        with self._lock:
            if self._text is not None and self._tokenizer is not None:
                return True
            try:
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = 8
                self._text = ort.InferenceSession(
                    str(self.settings.clip_text_model), sess_options=options, providers=["CPUExecutionProvider"]
                )
                self._tokenizer = SimpleBertTokenizer(self.settings.clip_vocab)
                logger.info("chinese-clip text onnx loaded")
                return True
            except Exception as exc:
                self._error = type(exc).__name__ + ": " + str(exc)
                logger.exception("failed to load chinese-clip text")
                self._text = None
                return False

    def encode_text(self, text: str) -> np.ndarray:
        if not self._load_text():
            return np.zeros((512,), dtype=np.float32)
        ids, mask, types = self._tokenizer.encode(text[:200])
        inputs = {}
        for item in self._text.get_inputs():
            name = item.name.lower()
            if "input_ids" in name:
                inputs[item.name] = ids
            elif "attention" in name:
                inputs[item.name] = mask
            elif "token_type" in name:
                inputs[item.name] = types
        if len(self._text.get_inputs()) == 1 and not inputs:
            inputs[self._text.get_inputs()[0].name] = ids
        output = self._run(self._text, inputs)
        return _normalize(output)[0]

    def encode_images(self, frames: list[np.ndarray], batch_size: int = 8) -> np.ndarray:
        if not frames or not self._load_vision():
            return np.zeros((0, 512), dtype=np.float32)
        vectors = []
        for start in range(0, len(frames), batch_size):
            batch = np.stack([_preprocess(frame) for frame in frames[start : start + batch_size]]).astype(np.float32)
            inputs = {}
            for item in self._vision.get_inputs():
                inputs[item.name] = batch
            vectors.append(_normalize(self._run(self._vision, inputs)))
        return np.concatenate(vectors, axis=0)

    @staticmethod
    def _run(session, inputs: dict) -> np.ndarray:
        names = [item.name for item in session.get_outputs()]
        preferred = next(
            (name for name in names if name in {"image_embeds", "text_embeds", "embeddings"}), None
        )
        if preferred is None:
            preferred = next((name for name in names if "embeds" in name.lower()), names[0])
        output = session.run([preferred], inputs)[0]
        array = np.asarray(output, dtype=np.float32)
        if array.ndim == 3:
            array = array[:, 0, :]
        return array.reshape(array.shape[0], -1)


def _preprocess(frame: np.ndarray) -> np.ndarray:
    image = cv2.resize(frame, (224, 224), interpolation=cv2.INTER_AREA)
    image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    image = (image - CLIP_MEAN) / CLIP_STD
    return np.transpose(image, (2, 0, 1))


def _normalize(array: np.ndarray) -> np.ndarray:
    array = np.asarray(array, dtype=np.float32)
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    array = array / np.maximum(norms, 1e-8)
    return array.astype(np.float32)