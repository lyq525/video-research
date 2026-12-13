"""集中式配置。

设计要点（质量属性）：
- 可部署性：运行参数通过环境变量覆盖；运行前需准备依赖、前端构建和本地权重。
- 可修改性：路径一律由 data_dir 派生，测试中只需替换 data_dir 即可完全隔离。
- 能源效率：抽帧数、候选集大小、缓存等"能耗相关"参数集中在此，便于统一调优。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    return default if value is None or value == "" else value


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str) -> tuple[str, ...]:
    raw = os.getenv(name, "")
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """不可变配置对象：线程安全，可安全地在请求之间共享。"""

    app_name: str = "视界 VidScope"
    version: str = "1.0.0"
    env: str = "dev"

    data_dir: Path = PROJECT_ROOT / "data"
    templates_dir: Path = PROJECT_ROOT / "frontend" / "templates"
    static_dir: Path = PROJECT_ROOT / "frontend" / "static"
    lexicon_path: Path = PROJECT_ROOT / "backend" / "encoder" / "data" / "concepts.json"

    # 视频处理
    encoder_backend: str = "openclip"
    openclip_model: str = "ViT-B-32"
    openclip_weights: str = ""
    query_translation: str = "opus-mt"
    translation_model_dir: str = ""
    device: str = "auto"
    frames_per_video: int = 8
    frame_size: int = 224
    max_upload_mb: int = 200
    max_duration_s: int = 180
    min_duration_s: float = 0.8
    thumbnail_count: int = 3

    # 检索
    default_top_k: int = 5
    max_top_k: int = 48
    candidate_k: int = 20
    alpha: float = 0.4
    concept_temperature: float = 0.12
    min_score: float = 0.05
    query_cache_size: int = 256
    query_cache_ttl_s: int = 300
    manual_tag_weight: float = 0.35
    text_signal_weight: float = 0.20
    enable_ocr: bool = True
    enable_asr: bool = True
    text_max_seconds: int = 120
    ocr_frames: int = 4
    clip_signal_weight: float = 0.80

    # 后台任务
    workers: int = 2
    job_max_attempts: int = 3
    job_retry_base_s: float = 1.0
    job_poll_interval_s: float = 0.4
    job_heartbeat_s: float = 10.0
    job_stale_after_s: float = 120.0

    # 安全
    api_key: str = ""
    cors_origins: tuple[str, ...] = ()
    rate_search_per_min: int = 120
    rate_upload_per_min: int = 10
    max_query_len: int = 200

    # 其他
    log_level: str = "INFO"
    webhook_url: str = ""
    enable_faiss: bool = True
    serve_ui: bool = True
    demo_mode: bool = False

    # ---- 派生路径（由 data_dir 统一派生，便于整体迁移与测试隔离） ----
    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def translation_path(self) -> Path:
        if self.translation_model_dir:
            return Path(self.translation_model_dir).expanduser().resolve()
        return self.models_dir / "opus-mt-zh-en-ct2"

    @property
    def text_dir(self) -> Path:
        return self.data_dir / "text"

    @property
    def asr_model_path(self) -> Path:
        return self.models_dir / "vosk-model-small-cn-0.22"

    @property
    def clip_vision_model(self) -> Path:
        return self.models_dir / "cn_clip_vision.onnx"

    @property
    def clip_text_model(self) -> Path:
        return self.models_dir / "cn_clip_text.onnx"

    @property
    def clip_vocab(self) -> Path:
        return self.models_dir / "clip_vocab.txt"

    @property
    def clip_index_path(self) -> Path:
        return self.data_dir / "clip" / "index.npz"

    @property
    def model_path(self) -> Path:
        # 与 data_dir 绑定：测试换数据目录时模型也自动隔离
        return self.data_dir / "model" / "local_encoder.npz"

    @property
    def active_model_path(self) -> Path:
        if self.encoder_backend == "local":
            return self.model_path
        return (Path(self.openclip_weights).expanduser().resolve() if self.openclip_weights
                else self.models_dir / "open_clip_model.safetensors")

    @property
    def embedding_dim(self) -> int:
        return 512 if self.encoder_backend == "openclip" else 42

    @property
    def frontend_dist(self) -> Path:
        return PROJECT_ROOT / "frontend" / "dist"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def videos_dir(self) -> Path:
        return self.data_dir / "videos"

    @property
    def thumbs_dir(self) -> Path:
        return self.data_dir / "thumbs"

    @property
    def features_dir(self) -> Path:
        base = self.data_dir / "features"
        return base / "openclip" if self.encoder_backend == "openclip" else base

    @property
    def index_dir(self) -> Path:
        base = self.data_dir / "index"
        return base / "openclip" if self.encoder_backend == "openclip" else base

    @property
    def quarantine_dir(self) -> Path:
        return self.data_dir / "quarantine"

    @property
    def backups_dir(self) -> Path:
        base = self.data_dir / "backups"
        return base / "openclip" if self.encoder_backend == "openclip" else base

    @property
    def corpus_dir(self) -> Path:
        return self.data_dir / "corpus"

    @property
    def index_bundle_path(self) -> Path:
        return self.index_dir / "index.npz"

    @property
    def index_meta_path(self) -> Path:
        return self.index_dir / "index.json"

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.videos_dir,
            self.thumbs_dir,
            self.features_dir,
            self.index_dir,
            self.quarantine_dir,
            self.backups_dir,
            self.text_dir,
            self.models_dir,
            self.data_dir / "clip",
        ):
            path.mkdir(parents=True, exist_ok=True)
        self.model_path.parent.mkdir(parents=True, exist_ok=True)

    def with_overrides(self, **kwargs: object) -> "Settings":
        return replace(self, **kwargs)  # type: ignore[arg-type]

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(_env_str("VIDSCOPE_DATA_DIR", str(PROJECT_ROOT / "data"))).expanduser()
        if not data_dir.is_absolute():
            data_dir = (PROJECT_ROOT / data_dir).resolve()
        return cls(
            env=_env_str("VIDSCOPE_ENV", "dev"),
            data_dir=data_dir,
            encoder_backend=_env_str("VIDSCOPE_ENCODER", "openclip"),
            openclip_model=_env_str("VIDSCOPE_OPENCLIP_MODEL", "ViT-B-32"),
            openclip_weights=_env_str("VIDSCOPE_OPENCLIP_WEIGHTS", ""),
            query_translation=_env_str("VIDSCOPE_QUERY_TRANSLATION", "opus-mt"),
            translation_model_dir=_env_str("VIDSCOPE_TRANSLATION_MODEL_DIR", ""),
            device=_env_str("VIDSCOPE_DEVICE", "auto"),
            frames_per_video=max(2, _env_int("VIDSCOPE_FRAMES", 8)),
            max_upload_mb=_env_int("VIDSCOPE_MAX_UPLOAD_MB", 200),
            max_duration_s=_env_int("VIDSCOPE_MAX_DURATION_S", 180),
            candidate_k=max(1, _env_int("VIDSCOPE_CANDIDATES", 20)),
            alpha=min(1.0, max(0.0, _env_float("VIDSCOPE_ALPHA", 0.4))),
            manual_tag_weight=min(1.0, max(0.0, _env_float("VIDSCOPE_MANUAL_TAG_WEIGHT", 0.35))),
            text_signal_weight=min(1.0, max(0.0, _env_float("VIDSCOPE_TEXT_WEIGHT", 0.20))),
            enable_ocr=_env_bool("VIDSCOPE_OCR", True),
            enable_asr=_env_bool("VIDSCOPE_ASR", True),
            text_max_seconds=max(10, _env_int("VIDSCOPE_TEXT_MAX_SECONDS", 120)),
            ocr_frames=max(1, _env_int("VIDSCOPE_OCR_FRAMES", 4)),
            clip_signal_weight=min(1.0, max(0.0, _env_float("VIDSCOPE_CLIP_WEIGHT", 0.80))),
            workers=max(1, _env_int("VIDSCOPE_WORKERS", 2)),
            api_key=_env_str("VIDSCOPE_API_KEY", ""),
            cors_origins=_env_list("VIDSCOPE_CORS_ORIGINS"),
            rate_search_per_min=_env_int("VIDSCOPE_RATE_SEARCH", 120),
            rate_upload_per_min=_env_int("VIDSCOPE_RATE_UPLOAD", 10),
            log_level=_env_str("VIDSCOPE_LOG_LEVEL", "INFO").upper(),
            webhook_url=_env_str("VIDSCOPE_WEBHOOK_URL", ""),
            enable_faiss=_env_bool("VIDSCOPE_ENABLE_FAISS", True),
            demo_mode=_env_bool("VIDSCOPE_DEMO_MODE", False),
        )
