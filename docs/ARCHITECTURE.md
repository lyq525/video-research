# 架构设计说明

2026-12-08 补充：已有 FAISS 与 ID 的版本化磁盘导出、成对索引备份、无模型删除、模拟前端及三组离线实验工具；实际运行边界见 [代码交接](OFFLINE_CODE_HANDOFF.md)。

## 当前架构 2026 年 12 月 7 日

已确定采用预训练 OpenCLIP ViT-B/32，不训练新的概念模型。前端迁为 Vue3 SFC + Vite，生产构建由 FastAPI 同源提供。参见 [当前实现与验收边界](OPENCLIP_VUE3.md) 和 [ADR 0007](adr/0007-openclip-vue3.md)。

```mermaid
flowchart LR
  UI[Vue3 搜索 / 视频库 / 系统页] --> API[FastAPI /api]
  API --> Q[持久化任务队列]
  Q --> SAMPLE[OpenCV 均匀 8 帧]
  SAMPLE --> IMG[共享 OpenCLIP 图像编码器]
  IMG --> CACHE[512维 float32 归一化帧 / 视频缓存]
  CACHE --> IDX[FAISS FlatIP / NumPy 精确粗排]
  API --> TXT[共享 OpenCLIP 文本编码器]
  TXT --> IDX
  IDX --> TOP[Top20 候选，至少覆盖 K]
  TOP --> FINE[max 帧相似度]
  FINE --> RANK[0.4粗排 + 0.6精排 / 单阶段开关]
  RANK --> UI
  Q --> DB[(SQLite 视频 / 作业 / 审计)]
  API --> DB
  W[本地 ViT-B/32 权重] --> IMG
  W --> TXT
```

模型通过 provider 复用，推理路径不训练、不自动下载。视频仅入库时编码；查询仅编码文本。模型 SHA256 与实现标识用于缓存版本校验，旧 42 维数据目录与新 OpenCLIP 特征/索引隔离。缺少权重、特征版本不一致时明确报错，不回退。概念标签、Chinese-CLIP 概念投影和标题信号不混入当前基线。

当前代码及模拟测试已完成，真实模型、FAISS、HTTP 和语义效果还需按交接文档验收。以下章节保留为 **legacy local 模式历史设计**，其中模型/前端/指标不代表当前默认路线。

> 视界 VidScope —— 轻量、可解释、无外部大模型依赖的视频语义检索系统

## 1. 目标与约束

课程方案要求"模块化单体 + 两阶段检索"，并明确不需要训练 CLIP、不引入微服务治理成本。
本项目在此约束上进一步收紧了一条：**默认语义检索不接入云端 API 或生成式 LLM**；可选本地 Chinese-CLIP 图像塔只做离线增强，缺失时自动降级。
因此核心检索由本地可训练的双编码器完成：

```
手工视觉特征（颜色/结构/纹理/运动/构图）
        │  PCA
        ▼
   概念空间（42 个中英双语概念）
        ▲
        │  字符 n-gram + 双语概念词典 + 岭回归
   自然语言查询
```

约束带来的直接结果是：模型只有约 3 MB、CPU 单机可跑、完全离线、每个分数都能解释。
代价是开放域的视觉语义能力弱于 CLIP；本项目用"概念本体 + 用户反馈 + 可扩展编码器端口"来弥补，
并在报告中诚实记录这一权衡。

## 2. 架构风格

**模块化单体 + 端口与适配器（六边形）+ 两阶段检索流水线**。

```mermaid
flowchart LR
  subgraph 前端
    UI[服务端渲染页面<br/>Jinja2 + 原生 JS]
  end
  subgraph 接入层
    API[FastAPI 路由<br/>/api/*]
    MW[中间件<br/>请求ID / 安全头 / 限流 / 压缩]
  end
  subgraph 应用层
    S1[检索服务]
    S2[入库服务]
    S3[任务队列]
    S4[索引服务]
    S5[系统服务]
  end
  subgraph 领域层
    D[Video / Job / ConceptScore<br/>SearchOutcome]
  end
  subgraph 适配器
    E[本地双编码器<br/>EncoderPort]
    R[SQLite 仓储<br/>Repository]
    I[NumPy 索引<br/>IndexStore]
    M[OpenCV 媒体处理]
    Q[线程池任务执行]
  end
  UI --> API --> MW --> S1 & S2 & S3 & S4 & S5
  S1 & S2 & S4 --> D
  S1 --> E & I
  S2 --> M & E & I
  S3 --> Q
  S5 --> R
  S1 & S2 --> R
```

**为什么不是微服务**：课程规模（数十段视频、单机演示）下，微服务只会引入部署、网络、
一致性成本，而质量属性收益接近于零。模块边界通过 Python 包、Protocol 端口与组合根保持，
未来确实需要拆分时，替换适配器即可，不必重写业务逻辑。

## 3. 逻辑视图：模块与职责

| 层 | 模块 | 职责 | 关键接口 |
|---|---|---|---|
| 接入 | `backend/api/*` | 参数校验、HTTP 契约、限流、鉴权 | `GET /api/search`, `POST /api/videos` |
| 接入 | `backend/main.py` | 应用工厂、生命周期、中间件、错误信封 | `create_app()` |
| 应用 | `services/retrieval.py` | 两阶段检索、融合、反馈重排、解释 | `search()`, `similar()` |
| 应用 | `services/indexing.py` | 入库编排、索引重建 | `IngestService.process()`, `IndexService.rebuild()` |
| 应用 | `services/jobs.py` | 持久化队列、原子领取、心跳、重试、取消 | `JobQueue.submit()` |
| 应用 | `services/media.py` | 安全落盘、探测、抽帧、缩略图、隔离 | `store_upload()`, `extract()` |
| 应用 | `services/model_provider.py` | 模型热加载与失效降级 | `get()`, `require()` |
| 领域 | `domain/models.py` | 与框架无关的实体与值对象 | `Video`, `Job`, `SearchHit` |
| 适配器 | `encoder/visual.py` | 手工视觉特征（589 维/帧） | `extract_video()` |
| 适配器 | `encoder/text.py` | 双语词典匹配、字符 n-gram、文本岭回归 | `Lexicon.match()`, `TextModel.predict()` |
| 适配器 | `encoder/model.py` | PCA + 概念空间双编码器 | `encode_video()`, `encode_query()` |
| 适配器 | `repository/*` | SQLite 元数据、任务、反馈、审计 | `VideoRepository` 等 |
| 适配器 | `repository/index_store.py` | 索引原子持久化、校验、备份 | `save()`, `load()` |
| 组合根 | `container.py` | 唯一装配点 | `build_container()` |

依赖方向：`api → services → domain`，适配器只被组合根注入；
领域层不 import FastAPI / SQLite / OpenCV。

## 4. 运行时视图

### 4.1 上传 → 可检索

```mermaid
sequenceDiagram
  participant U as 用户
  participant API as FastAPI
  participant M as MediaService
  participant DB as SQLite
  participant Q as JobQueue
  participant W as Worker
  participant I as IndexService
  U->>API: POST /api/videos (multipart)
  API->>M: 流式落盘 + 魔数校验 + 探测 + SHA-256
  M-->>API: StoredUpload
  API->>DB: INSERT video(QUEUED) + job(QUEUED)
  API-->>U: 202 {video_id, job_id}
  W->>Q: claim_next() (BEGIN IMMEDIATE)
  W->>M: 抽帧 + 特征 + 缩略图
  W->>DB: 保存 video_concepts, status=READY
  W->>I: rebuild() 原子替换索引
  W->>DB: job=DONE, progress=1.0
  U->>API: GET /api/jobs/{id} (轮询进度)
```

### 4.2 检索

```mermaid
sequenceDiagram
  participant U as 用户
  participant R as RetrievalService
  participant E as 本地双编码器
  participant C as TTL 缓存
  participant I as 内存索引
  U->>R: search(q, k, mode, alpha)
  R->>C: 查询缓存（含索引版本 + 反馈签名）
  alt 命中
    C-->>R: SearchOutcome
  else 未命中
    R->>E: encode_query(q) → 概念向量 + 命中词
    R->>I: video_vecs @ q → Top-N 候选
    R->>I: 候选帧向量 @ q → 逐帧最大值
    R->>R: α·粗排 + (1−α)·精排 + 反馈调整
    R->>C: 写入缓存
  end
  R-->>U: hits + 概念解释 + 最佳匹配时刻 + 延迟
```

## 5. 数据视图

- **SQLite**（WAL）：`videos`、`video_concepts`、`jobs`、`feedback`、`audit`、`query_stats`、`meta`。
- **特征文件**：`data/features/<video_id>.npz`，保存每帧 589 维特征与时间戳；
  入库后特征与视频解耦，重建模型/索引无需重新解码视频（能源效率 + 可测试性）。
- **索引包**：`data/index/index.npz` + `index.json`：
  - `video_vecs` (N×C)：视频级概念分布；
  - `frame_vecs` (N×T×C)：帧级概念分布，用于精排；
  - `frame_times` (N×T)：最佳匹配时刻定位；
  - SHA-256 + 版本号，原子替换，保留 3 份备份。
- **模型包**：`data/model/local_encoder.npz`：PCA 均值/主成分、视频与帧的岭回归权重、
  文本 n-gram 投影、概念表、版本与训练指标。

## 6. 部署视图

```mermaid
flowchart TB
  B[浏览器] -->|HTTP| N[Uvicorn/FastAPI<br/>单进程]
  N --> T1[Job worker #1]
  N --> T2[Job worker #2]
  N --> DB[(SQLite WAL)]
  T1 & T2 --> FS[(data/videos, features, thumbs, index)]
  N --> FS
```

单机、单进程、零外部服务；容器化时仅挂载 `data/` 卷。
横向扩展需要共享存储与索引服务，当前版本明确不做（见 ADR-0002）。

## 7. 关键决策

| 编号 | 决策 | 理由 |
|---|---|---|
| ADR-0001 | 模块化单体而非微服务 | 课程规模下治理成本 > 收益 |
| ADR-0002 | SQLite + 文件 + NumPy 扁平索引 | 零外部依赖、可离线、可备份 |
| ADR-0003 | 本地双编码器而非预训练 CLIP | 满足"不接入已有大模型"的要求，CPU 可跑、可解释 |
| ADR-0004 | 两阶段检索（向量粗排 + 帧级精排） | 兼顾召回与延迟，可实验对照 |
| ADR-0005 | SQLite 持久化任务队列 | 进程重启不丢任务，代价是实现简单 |
| ADR-0006 | 服务端渲染 + 原生 JS | 无构建步骤，部署与调试成本最低 |

详见 `docs/adr/`。

## 8. 质量属性与战术

十项质量属性的场景、战术、代码位置与验证证据见 [TACTICS.md](TACTICS.md)；
可量化的场景表见 [QUALITY_SCENARIOS.md](QUALITY_SCENARIOS.md)；
实验数据见 [EVALUATION.md](EVALUATION.md)。

## 9. 演进路线

详细的演进计划、质量属性影响与验收门禁见 [ARCHITECTURE-CHANGE-PLAN.md](ARCHITECTURE-CHANGE-PLAN.md)。

1. **可选编码器**：实现 `EncoderPort` 接入 OpenCLIP（延迟绑定，默认不启用）。
2. **索引适配器**：数据量 >10 万时替换为 FAISS/HNSW，接口不变。
3. **多进程 worker**：队列已持久化，横向扩展只需共享 `data/`。
4. **对象存储**：把 `data/videos` 换成 S3 适配器，媒体服务接口不变。
