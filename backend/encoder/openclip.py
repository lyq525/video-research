"""OpenCLIP adapter. Only explicit local weights; no automatic downloads.

encode_frames/encode_video consume already encoded image features, not the
legacy 589-D handcrafted descriptors. The provider loads one model per process.
"""
from __future__ import annotations

import hashlib
import threading
from types import SimpleNamespace

import numpy as np

from ..domain.models import QueryEncoding
from ..services.reranker import normalize_vectors
from .model import ModelNotReadyError
from .translation import LocalQueryTranslator


class OpenClipEncoder:
    name = "openclip"
    dim = 512
    concept_ids: list[str] = []

    def __init__(self, settings):
        path = settings.active_model_path
        if not path.is_file():
            raise ModelNotReadyError(f"OpenCLIP 本地权重不存在: {path}")
        if settings.openclip_model != "ViT-B-32":
            raise ModelNotReadyError("当前特征契约只支持 ViT-B-32 (512 维)")
        if settings.device not in {"auto", "cpu", "cuda"}:
            raise ModelNotReadyError("VIDSCOPE_DEVICE 必须为 auto/cpu/cuda")
        try:
            import torch
            import open_clip
        except ImportError as exc:
            raise ModelNotReadyError("缺少 OpenCLIP/PyTorch 依赖，请在独立环境准备后重启") from exc
        self.torch = torch
        self.device = ("cuda" if torch.cuda.is_available() else "cpu") if settings.device == "auto" else settings.device
        if self.device == "cuda" and not torch.cuda.is_available():
            raise ModelNotReadyError("配置为 CUDA，但当前 PyTorch 无可用 CUDA 设备")
        # ViT-B-32 uses the packaged tokenizer/config; pretrained is a verified
        # local file path, never a remote model name or URL.
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(
            "ViT-B-32", pretrained=str(path), device=self.device,
        )
        self.model.eval()
        self.tokenizer = open_clip.get_tokenizer("ViT-B-32")
        self.model_path = path
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        self.version = "openclip:ViT-B-32:rgb224-v1:" + digest.hexdigest()
        self.meta = SimpleNamespace(version=self.version)
        self._lock = threading.Lock()
        self.query_translator = LocalQueryTranslator(settings)

    @property
    def query_version(self):
        # Query translation must invalidate search caches, not image features.
        return self.version + ":" + self.query_translator.version

    def encode_images(self, frames, batch_size=8):
        from PIL import Image
        torch = self.torch
        if not frames:
            return np.empty((0, self.dim), dtype=np.float32)
        vectors = []
        with self._lock, torch.inference_mode():
            for start in range(0, len(frames), batch_size):
                # OpenCV supplies BGR; the model preprocess expects RGB PIL.
                images = [self.preprocess(Image.fromarray(frame[:, :, ::-1].copy()))
                          for frame in frames[start:start + batch_size]]
                result = self.model.encode_image(torch.stack(images).to(self.device))
                vectors.append(result.float().cpu().numpy())
        return self.encode_frames(np.concatenate(vectors))

    def encode_frames(self, features):
        array = np.asarray(features)
        if array.ndim != 2 or array.shape[1] != self.dim or not len(array):
            raise ValueError("OpenCLIP frame features must have shape (T, 512), T > 0")
        array = normalize_vectors(array)
        if np.any(np.linalg.norm(array, axis=1) == 0):
            raise ValueError("OpenCLIP frame features cannot contain zero vectors")
        return array

    def encode_video(self, features):
        vector = normalize_vectors(self.encode_frames(features).mean(axis=0))
        if not np.any(vector):
            raise ValueError("OpenCLIP mean video vector is zero")
        return vector

    def encode_query(self, text):
        prepared = self.query_translator.prepare(text)
        with self._lock, self.torch.inference_mode():
            tokens = self.tokenizer([prepared.text]).to(self.device)
            vector = self.model.encode_text(tokens).float().cpu().numpy()[0]
        vector = normalize_vectors(vector)
        if vector.shape != (self.dim,) or not np.any(vector):
            raise ValueError("OpenCLIP returned an invalid text vector")
        notes = ("中文查询经本地 OPUS-MT 译成英文；翻译可能影响细节",) if prepared.translated else ()
        return QueryEncoding(vector, (), tuple(prepared.text.split()), "openclip", notes,
                             encoded_text=prepared.text)

    def explain(self, vector, top=4):
        # CLIP dimensions are not named semantic classes.
        return []

    def info(self):
        translation = self.query_translator.info()
        return {"encoder": self.name, "version": self.version, "dim": self.dim,
                "device": self.device, "model_bytes": self.model_path.stat().st_size,
                "model": "ViT-B-32", "ready": True,
                "language": "zh,en" if translation["ready"] else "en",
                "query_translation": translation}


class OpenClipFeatureExtractor:
    """Uniform OpenCV sampling + the shared provider's image encoder."""
    name = "openclip-frames-v1"
    dim = 512

    def __init__(self, provider):
        self.provider = provider

    def extract_video(self, path, n_frames=8, *, collect_frames=True, on_progress=None):
        import cv2
        encoder = self.provider.require()
        cap = cv2.VideoCapture(path)
        try:
            count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            fps = float(cap.get(cv2.CAP_PROP_FPS))
            if not cap.isOpened() or count < 1 or fps <= 0:
                raise ValueError("Cannot decode video metadata")
            frames, times = [], []
            for position in np.linspace(0, count - 1, n_frames, dtype=int):
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(position))
                ok, frame = cap.read()
                if ok:
                    frames.append(frame)
                    times.append(float(position / fps))
            if not frames:
                raise ValueError("No frames decoded")
            # Short/damaged videos repeat the last valid sample to keep T fixed.
            while len(frames) < n_frames:
                frames.append(frames[-1].copy())
                times.append(times[-1])
            features = encoder.encode_images(frames)
            if on_progress:
                on_progress(1.0)
            return (features, np.asarray(times, dtype=np.float32),
                    {"encoder_version": encoder.meta.version, "sampled": n_frames, "fps": fps},
                    frames if collect_frames else [])
        finally:
            cap.release()
