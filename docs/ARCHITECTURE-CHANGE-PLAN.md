# 架构改动计划

> 目标：在不破坏现有"模块化单体 + 端口适配器 + 两阶段检索"的前提下，
> 把系统从"能检索"推进到"**可解释、可纠正、可扩展**"。
> 本文既记录**本次已实施的改动**，也给出后续三次架构演进的详细计划、质量属性影响与验收门禁。

---

## 1. 原则

1. **端口优先**：新能力优先通过既有端口（`EncoderPort`、`IndexPort`、仓储）接入，不改检索主链路。
2. **可选信号、可降级**：任何新信号都必须能通过配置关闭，缺失时退化为原行为。
3. **向后兼容**：数据库、索引、API 的新增字段必须可选；旧数据/旧客户端不崩。
4. **证据驱动**：每个改动都有指标、测试与回滚方式；没有证据的改动不进主干。
5. **一次只改一个变量**：便于归因，避免"模型 + 索引 + UI 一起换"。

---

## 2. 当前基线

```
api → services → domain
        ├── retrieval：视觉粗排 + 帧级精排 + 标题信号 + 人工标签
        ├── indexing：入库编排 + 增量追加 + 全量重建
        ├── jobs：SQLite 队列 + 心跳 + 重试
        └── media / metadata / explain
adapters：SQLite、NumPy 索引、OpenCV、本地双编码器
```

当前索引包含：`video_vecs`、`frame_vecs`、`frame_times`、`text_vecs`、概念表、版本与校验和。
检索分数 = 视觉（粗排/精排）+ 标题信号 + 人工标签；所有信号都可配置权重。

---

## 3. 变更 1（已实施）：相似视频 + 可解释分数

### 3.1 目标与非目标

**目标**

- 从"找到一段"扩展到"顺着一段找下去"：给定视频，返回相似视频；
- 每个结果能解释"为什么是它"：分数来源 + 共同概念 + 最佳时刻；
- 不新增数据库表、不改索引格式、不重训模型。

**非目标**

- 不做跨模态生成式解释（不接 LLM）；
- 不做用户可见的"相关度百分比"承诺；
- 不改变现有 `/api/search` 的必填字段。

### 3.2 逻辑视图

```mermaid
flowchart LR
  R[RetrievalService] -->|SearchHit + signals/reasons| S[api/serializers.py]
  S --> Q[/api/search/]
  S --> V[/api/videos/{id}/similar/]
  R --> E[services/explain.py]
  U[UI: player dialog] --> V
  U --> Q
```

新增/修改：

| 模块 | 变更 | 原因 |
|---|---|---|
| `services/explain.py` | 新增：`build_signals / build_search_reasons / build_similar_reasons` | 解释口径与排序解耦，可单测 |
| `api/serializers.py` | 新增：`hit_out()` | search / videos 共用一份字段映射 |
| `domain/models.py` | `ScoreSignal`；`SearchHit.signals/reasons` | 结构化解释，不拼字符串 |
| `domain/schemas.py` | `SignalOut`；`HitOut.signals/reasons` | 对外契约，字段可选 |
| `services/retrieval.py` | 生成 signals/reasons；`similar()` 补充共同概念 | 复用现有向量与索引 |
| `api/videos.py` | `GET /api/videos/{id}/similar` | REST 语义更清晰 |
| `frontend/` | 播放弹窗内"为什么是它" + 相似视频条 | 可解释与探索式检索 |

### 3.3 接口契约

```json
{
  "video_id": "vid_13037",
  "score": 0.598,
  "signals": [
    {"name": "coarse", "value": 0.265},
    {"name": "fine", "value": 0.603},
    {"name": "title", "value": 0.901},
    {"name": "manual", "value": 0.0},
    {"name": "final", "value": 0.598}
  ],
  "reasons": ["概念匹配：羽毛球 0.21", "标题匹配 0.90", "最佳匹配 7.4s"],
  "manual_tags": [],
  "text_score": 0.901
}
```

`GET /api/videos/{id}/similar?k=6` 返回同一 `HitOut` 列表，`reasons` 为"共同概念 + 视觉相似度"。

### 3.4 时序

```mermaid
sequenceDiagram
  participant UI
  participant API
  participant R as RetrievalService
  participant I as 内存索引
  UI->>API: GET /api/videos/{id}/similar
  API->>R: similar(id, k)
  R->>I: 基础向量 @ 全库向量
  R->>R: 共同概念 / 分数
  R-->>API: SearchHit[]
  API-->>UI: HitOut[]（signals/reasons）
```

### 3.5 质量属性影响

| 属性 | 影响 | 处理 |
|---|---|---|
| 性能 | 新增一次 N×C 矩阵乘 + 一次 DB 读取 | 常驻内存；实测 < 1ms |
| 能源 | 查询路径无新模型 | 复用索引；无额外编码 |
| 可用性 | 模型/索引缺失时相似接口 503；UI 捕获后显示"没有相似" | 失败不影响主检索 |
| 可修改性 | 解释与序列化集中到两个模块 | 口径变化只改一处 |
| 可测试性 | 解释函数纯函数；新增 7 项测试 | 79 项测试全过 |
| 安全性 | video_id 走仓储校验；无路径拼接 | 404/503 语义清晰 |
| 可集成性 | 新字段可选；旧客户端忽略 | 不破坏现有契约 |
| 易用性 | 播放弹窗内解释 + 相似视频 | 无需离开页面 |
| 防护性 | 相似为空/异常时返回空列表，不写状态 | 无副作用 |

### 3.6 兼容与回滚

- **DB**：无变更；
- **索引**：无变更；
- **API**：只新增可选字段与路由；
- **回滚**：回退代码即可；已写入的解释字段不影响旧逻辑。

### 3.7 验收

- [x] `/api/videos/{id}/similar` 返回非空且含 `reasons`；
- [x] `/api/search` 每个命中含 `signals` 与 `reasons`；
- [x] 相似接口对不存在视频返回 404、无模型返回 503；
- [x] 79 项测试通过；
- [x] UI 在检索页与视频库都能打开相似视频。

---

## 4. 变更 2（已实施）：OCR / ASR 文本管道

### 4.1 目标

让 B 站/抖音这类"主题主要在口播与字幕里"的内容可被理解。**不接 LLM**，只做文本信号抽取。

### 4.2 架构

```mermaid
flowchart LR
  V[视频] --> A[ASR<br/>Vosk 中文小模型]
  V --> O[OCR<br/>RapidOCR 关键帧]
  A & O --> T[文本清洗/分句]
  T --> E[文本 → 概念向量]
  E --> X[(text_vecs / 文本段落)]
  X --> R[检索：标题 + ASR + OCR]
```

新增端口：

```python
class TranscriptPort(Protocol):
    name: str
    def transcribe(self, path: str) -> list[TextSegment]: ...

class OcrPort(Protocol):
    name: str
    def read(self, frames: list[np.ndarray]) -> list[TextSegment]: ...
```

- 任务：新增 `enrich` job；入库后由用户/API 触发，异步执行；
- 存储：`data/text/{video_id}.json`（段落、时间戳、来源），DB 记录 `text_status`；
- 索引：`text_vecs` 由 **标题 + ASR + OCR** 合并后编码；保留分段时间戳用于"定位到那句话"；
- 检索：沿用现有 `text_signal_weight`，可对 ASR/OCR 单独加权；
- 失败：文本失败不阻塞入库；状态标 `partial` / `unavailable`；
- 实现：`services/text_signals.py`（适配器）、`services/enrichment.py`（编排）、`POST /api/videos/{id}/enrich`、`GET /api/videos/{id}/text`。

### 4.3 质量属性

| 属性 | 影响 | 处理 |
|---|---|---|
| 能源 | ASR 是重活 | 仅对长视频/高价值视频开启；GPU 批处理；缓存 |
| 性能 | 查询不变（离线抽取） | 入库时间增加；异步队列 |
| 可用性 | ASR/OCR 故障 | 文本任务独立重试；视频仍可检索 |
| 可部署性 | 新依赖/权重 | 可选 `text-enrich` profile；不装也能跑 |
| 安全性/隐私 | 音频与文本落盘 | 可配置 TTL、删除接口、审计 |
| 可测试性 | 模型输出不稳定 | 固定样本 + 假 ASR/OCR 适配器 |
| 可修改性 | 供应商可换 | 端口 + 注册表 |

### 4.4 验收与实测

- [x] 静音素材（Mixkit）ASR 返回 `unavailable("no audio stream")`，不阻塞入库；
- [x] 有音轨的 B 站 56s 片段：Vosk ASR 4.7s 返回文本；
- [x] 4 关键帧 OCR：约 7s（1.75s/帧），单段文本任务约 4–8s；
- [x] 文本失败/缺失不影响视频检索；查询路径不跑 OCR/ASR；
- [ ] B 站 7 段主题 Top-1 的系统性复测（需要带音轨/字幕的测试集），留作下一步。

> 诚实说明：Vosk 小模型在体育口播/背景音上识别质量有限；OCR 对水印也较敏感。
> 当前实现的价值是"有文本可用的通路 + 可降级"，而不是宣称识别质量。

---

## 5. 变更 3（已实施）：Chinese-CLIP 图像塔 + 概念投影

### 5.1 为什么不是"把编码器整个换掉"

- 直接替换会改索引维度、训练管线、增量入库与回滚路径，风险大；
- CLIP 文本塔在本机 ONNX 导出上区分度不足（不同中文查询余弦 0.9+）；
- 因此采用**图像塔 + 线性概念投影**：视频仍是 42 维概念向量，查询仍走现有中文编码器，检索主链路不变。

### 5.2 架构

```mermaid
flowchart LR
  V[视频关键帧] --> C[Chinese-CLIP 图像塔 ONNX]
  C --> E[512 维图像向量]
  E --> P[ridge 投影 512→42]
  P --> X[(data/clip/index.npz)]
  Q[中文查询] --> T[现有概念编码器]
  T --> S[42 维内积 + 融合]
  X --> S
```

- 构建：`scripts/build_clip_index.py --frames 4`（157 段，126s）；
- 训练：`scripts/train_clip_projection.py`（157 段标签，秒级）；
- 查询：`ClipSignal.scores(qvec, video_ids)`，只做 42 维内积；
- 降级：索引/投影缺失 → 权重自动为 0；`VIDSCOPE_CLIP_WEIGHT=0` 可关闭。

### 5.3 质量属性

| 属性 | 影响 | 处理 |
|---|---|---|
| 性能 | 查询无 ONNX 推理 | 42 维内积，< 0.1ms |
| 能源 | 建索引一次 126s | 查询不跑图像塔；离线批处理 |
| 可部署性 | 模型 330MB + 索引 1.6MB | 可选依赖/模型下载脚本；缺失自动降级 |
| 可修改性 | 投影是独立文件 | 换模型/换投影不改检索服务 |
| 可测试性 | 信号可用合成索引测试 | `ClipSignal` 降级测试 + 端到端指标 |

### 5.4 验收与实测

- 5 折留出（CLIP 投影单独）：Hit@1 **0.755**；
- 5 折留出（视觉+标题+CLIP）：Hit@1 **0.816**、Recall@5 **0.900**、mAP@10 **0.828**；
- 已见语料（2026-12-05 归一化/候选并集版）：Hit@1 0.946、Recall@5 0.838、mAP@10 0.959
  （投影在全部语料上训练，只能当上界；旧版 1.000 不可直接比较）；
- 检索查询不加载 ONNX；`clip_signal_weight` 可一键归零。

---

## 6. 变更 4：索引与规模（ANN / 对象存储 / 分布式任务）

### 6.1 触发条件

- 视频量 > 10 万；
- 单机内存无法容纳索引；
- 入库吞吐成为瓶颈。

### 6.2 计划

| 层 | 现在 | 目标 | 端口 |
|---|---|---|---|
| 向量索引 | NumPy 扁平 | HNSW/IVF（FAISS/pgvector） | `IndexPort` |
| 媒体 | 本地文件 | 对象存储 + CDN | `MediaStorePort` |
| 任务 | SQLite + 线程 | Redis/SQS + worker 池 | `JobQueuePort` |
| 元数据 | SQLite | PostgreSQL | `Repository` |

### 6.3 质量属性

- 性能：ANN 召回/延迟曲线；分片；
- 可用性：索引副本、任务重放、健康检查；
- 可部署性：多服务编排；数据迁移脚本；
- 能源：批量 GPU、冷热分层；
- 可测试性：契约测试 + 双写影子索引。

### 6.4 验收

- 100 万段向量：P95 < 100ms，Recall@10 相对扁平 ≥ 0.95；
- 迁移可回滚；旧索引可读；
- 单视频成本与队列积压可观测。

---

## 7. 变更 5（可选）：多用户与权限

- OIDC/API Key → 用户/租户上下文；
- 视频与索引按租户隔离；
- 配额、审计、删除请求；
- 质量属性：安全性、可集成性、可运维性；
- 触发条件：从"个人/课程演示"走向"团队共享"。

---

## 8. 质量属性影响矩阵

| 变更 | 可用性 | 性能 | 能源 | 安全 | 防护 | 可修改 | 可测试 | 可部署 | 易用 | 可集成 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 相似+解释 | + | + | 0 | 0 | 0 | + | + | 0 | ++ | + |
| 2 OCR/ASR | + | 0 | − | − | − | + | + | − | ++ | + |
| 3 CLIP | 0 | − | − | 0 | 0 | + | + | − | + | + |
| 4 ANN/规模 | + | ++ | + | 0 | 0 | + | + | − | + | + |
| 5 多用户 | + | 0 | 0 | ++ | + | + | + | − | + | + |

> `+` 改善，`−` 变差/需要额外投入，`0` 基本不变。每项都必须在实施时用指标验证，不能只停留在表里。

---

## 9. 路线图与门禁

| 阶段 | 内容 | 产出 | 门禁 |
|---|---|---|---|
| 现在 | 相似 + 解释（已完成） | API/UI/测试 | 79 项测试；相似接口 200/404/503 |
| 已完成 | OCR/ASR 管道 | 文本 JSON、text_status、enrich API/UI | 静音降级；有音轨样本跑通 |
| 已完成 | CLIP 图像塔 + 投影 | clip index + projection | 留出 0.816；查询 < 0.1ms |
| 1–2 月 | ANN + 对象存储 | 百万级索引 | P95 < 100ms；迁移可回滚 |
| 后续 | 多用户/权限 | 租户隔离 | 越权测试 0 通过 |

每个阶段都必须：

1. 有可复现实验（数据、配置、命令）；
2. 有回滚开关（配置/适配器）；
3. 有质量属性证据（指标/测试）；
4. 不破坏上一阶段的验收。

---

## 10. 风险登记

| 风险 | 影响 | 缓解 |
|---|---|---|
| 标题/ASR 质量差 | 文本信号收益下降 | 权重可调；保留纯视觉路径；按域评测 |
| ASR/OCR 成本高 | 入库变慢/变贵 | 抽样、批处理、按需开启 |
| CLIP 权重不可得 | 无法切换 | 适配器可空；本地模型兜底 |
| 索引格式演进 | 旧索引不可读 | 版本号 + 兼容读取 + 自动重建 |
| UI 复杂化 | 易用性下降 | 渐进披露；默认只显示解释，不显示全部信号 |
| 合规 | 版权/隐私 | 官方/授权数据；TTL；删除接口；不分发 |

---

## 11. 结论

这次改动没有"换架构"，而是把已有架构的**三个扩展点**用起来：

- `RetrievalService` 作为唯一的排序编排点；
- `IndexPort` / `EncoderPort` 作为替换点；
- 配置权重作为降级/回滚开关。

后续每次演进都应遵循同一模式：**先加可选信号，再给证据，最后才谈替换模型或换存储**。