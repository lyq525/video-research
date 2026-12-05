# 质量属性 × 架构战术映射

> 本文件是课程报告的核心证据：每一项质量属性都给出
> **质量属性场景（刺激—响应—度量）→ 采用的战术 → 代码位置 → 验证证据 → 权衡**。
> 战术命名对齐 Bass《软件架构实践》第 5–12 章与课程 PPT。
> 本文件已被整理为可复用模板：[quality-tactics-template](../tools/quality-tactics-template/README.md)。

## 0. 总览

| 质量属性 | 关键场景 | 主要战术 | 主要实现 | 度量 / 证据 |
|---|---|---|---|---|
| 可用性 | worker 崩溃、索引损坏、模型缺失 | 心跳、条件监控、重试、回滚、降级、重新配置 | `services/jobs.py`, `repository/index_store.py`, `services/retrieval.py` | 崩溃恢复测试、校验和测试、`/health/ready` |
| 可部署性 | 新机器 10 分钟内跑起来 | 单命令启动、配置外置、零外部服务、健康检查、容器化 | `run.sh`, `Dockerfile`, `docker-compose.yml`, `config.py` | 一键脚本、Compose healthcheck |
| 能源效率 | 降低单位检索能耗 | 预计算、缓存、采样率控制、候选上限、小模型、空闲退避 | `services/indexing.py`, `services/retrieval.py`, `core/cache.py` | CPU 时间、估算焦耳、α/候选集实验 |
| 可集成性 | 外部标注/评测工具接入 | 统一接口、服务发现（OpenAPI）、接口裁剪、事件通知 | `api/*`, `services/events.py`, `encoder/ports.py` | OpenAPI、JSON 导出、Webhook |
| 可修改性 | 替换编码器、新增概念 | 封装、限制依赖、中介、抽象公共服务、延迟绑定 | `container.py`, `encoder/ports.py`, `concepts.json`, `config.py` | 端口替换测试、配置化参数 |
| 性能 | Top-8 检索 P95 达标 | 两阶段、候选上限、向量化、缓存、异步、压缩 | `services/retrieval.py`, `jobs.py`, `main.py` | P50/P95、单/两阶段对照实验 |
| 安全性 | 恶意上传、路径穿越、请求洪泛 | 识别/认证/授权、限制访问、限制暴露面、审计、反应 | `core/security.py`, `services/media.py`, `api/*` | 79 项测试、CSP/安全头、限流 |
| 防护性 | 损坏媒体、恶意索引文件、磁盘写满 | 沙箱解析、资源上限、完整性校验、原子写、隔离、备份 | `services/media.py`, `repository/index_store.py`, `core/errors.py` | 隔离区、SHA-256、`allow_pickle=False` |
| 可测试性 | 新成员快速补测 | 端口注入、测试替身、状态本地化、限制不确定性、断言 | `tests/`, `container.py`, `conftest.py` | 79 项自动化测试 |
| 易用性 | 新用户 2 分钟完成首次检索 | 支持用户主动（取消/重试）、系统主动（示例/解释/进度） | `frontend/*`, `api/jobs.py`, `services/retrieval.py` | 示例查询、概念解释、进度条、键盘快捷键 |

---

## 1. 可用性（Availability）

**目标**：系统在组件故障（进程崩溃、索引损坏、模型文件缺失、磁盘异常）时仍能提供核心服务，
并把故障影响限制在局部。

### 1.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 进程崩溃 / 磁盘写入中断 / 模型文件被替换 |
| 刺激 | worker 在执行入库任务时被杀；索引写入到一半断电 |
| 制品 | 任务队列、向量索引、检索服务 |
| 环境 | 正常运行 |
| 响应 | 任务自动重新排队；索引拒绝加载损坏版本并重建；检索返回降级结果 |
| 响应度量 | 任务不丢失；恢复时间 < 1 次轮询周期；损坏索引 0 次被使用 |

### 1.2 战术与实现

| 战术 | 实现 | 说明 |
|---|---|---|
| **Heartbeat（心跳）** | `JobQueue._maintenance_loop()` 每 10s 刷新活跃任务心跳；`JobRepository.recover_stale()` 扫描超时任务 | worker 崩溃后，RUNNING 任务在 `job_stale_after_s`（默认 120s）后自动回到队列 |
| **Timestamp（时间戳）** | `heartbeat_at`、`next_run_at`、`updated_at` | 判断任务是否失联、是否到重试时间 |
| **Condition Monitoring（条件监控）** | `/health/ready` 检查数据库、模型、索引、磁盘、队列；`/health/live` 仅检查进程 | 运维与容器编排可区分"活着"与"可服务" |
| **Retry（重试）** | `JobRepository.fail_or_retry()`：指数退避 `base·2^(attempt-1)`，上限 3 次 | 瞬时故障（I/O 抖动、模型暂缺）可自愈 |
| **Rollback（回滚）** | `IndexStore.save()` 先写临时文件，`os.replace` 原子替换；保留最近 3 份索引备份 | 半写索引永不生效 |
| **Degradation（降级）** | 检索中帧级精排异常时自动退回单阶段并提示；模型缺失时返回 503 + 明确修复指引 | 核心检索不被次要功能拖垮 |
| **可选信号降级** | 旧索引没有标题向量、标题缺失或为占位（mixkit-123）时返回零向量，检索自动退化为纯视觉 | 元数据信号失败不影响主链路 |
| **可选模型降级** | OCR/ASR/CLIP 未安装或模型文件缺失时，`available=false`，对应信号权重自动为 0；文本任务标 `unavailable` | 基础检索不需要 800MB 可选模型 |
| **无音轨降级** | 静音素材的 ASR 返回 `unavailable("no audio stream")`，不把正常素材当故障 | Mixkit 语料全部静音仍可正常运行 |
| **Reconfiguration（重新配置）** | `ModelProvider` 按 mtime 热加载模型；索引缺失时 `ensure_loaded()` 自愈重建 | 重新训练后无需重启服务 |
| **Removal from service（移出服务）** | 处理失败的视频标记 `FAILED`，不进入索引；上传阶段拦截的文件进入隔离区 | 毒数据不污染检索结果 |
| **Transactions（事务）** | SQLite 事务 + WAL；任务领取使用 `BEGIN IMMEDIATE` | 避免同一任务被两个 worker 重复执行 |

**关键代码**

- `backend/services/jobs.py`：`claim_next()`、`fail_or_retry()`、`recover_stale()`、`_execute()`
- `backend/repository/index_store.py`：`save()`、`load()`、校验和与备份轮转
- `backend/services/indexing.py`：`ensure_loaded()`、`_rebuild_locked()`
- `backend/main.py`：lifespan 启停、`/health/live`、`/health/ready`

**验证**

- `tests/integration/test_jobs.py::test_stale_job_recovery`：心跳过期任务被重新排队。
- `tests/integration/test_jobs.py::test_missing_source_file_fails_after_retries`：源文件丢失时重试后进入终态失败。
- `tests/unit/test_index_store.py::test_checksum_detects_corruption`：篡改索引后拒绝加载。
- `tests/integration/test_api.py::test_ready_is_503_without_model`：模型缺失时 readiness 明确失败。

**权衡**：未实现多副本热备（单机课程项目不需要，且会显著增加部署复杂度）；
心跳恢复的代价是一个任务可能被重复执行，因此入库流程设计为**幂等**（按 SHA-256 去重、索引整体重建）。

---

## 2. 可部署性（Deployability）

**目标**：从拿到源码到可演示，只需要一条命令；运行环境不依赖公网与外部服务。

### 2.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 助教 / 组员 |
| 刺激 | 在一台干净机器上部署并演示 |
| 制品 | 全部可执行文件与数据 |
| 环境 | 单机、无 GPU、可能无外网 |
| 响应 | 安装依赖 → 导入语料 → 训练 → 建索引 → 启动 |
| 响应度量 | ≤ 10 分钟完成（已缓存依赖与语料时 ≤ 2 分钟） |

### 2.2 战术与实现

| 战术 | 实现 |
|---|---|
| **单命令启动** | `./run.sh`（默认启动服务）；`./run.sh setup` 完成首次准备 |
| **配置外置** | `backend/config.py` 读取 `VIDSCOPE_*` 环境变量；`.env.example` 给出全部可调项 |
| **零外部服务** | SQLite + 本地文件 + 进程内线程池，无 Redis/MySQL/消息队列 |
| **离线资产** | 模型权重来自本仓库训练（约 3MB），语料随仓库分发；运行时无任何外部请求 |
| **健康检查** | `/health/live`（存活）、`/health/ready`（可服务）、`/metrics` |
| **容器化** | `Dockerfile` + `docker-compose.yml`，数据卷挂载 `./data`，内置 HEALTHCHECK |
| **自愈启动** | 启动时若索引缺失但存在 READY 视频，`ensure_loaded()` 自动重建 |
| **可移植** | 仅依赖 numpy/opencv/fastapi；CPU-only，无 CUDA、无系统级服务 |

**验证**：`README.md` 的"快速开始"在空目录执行 `./run.sh setup` 可复现；
Compose 的 healthcheck 与 Dockerfile 的 HEALTHCHECK 均指向 `/health/live`。

**权衡**：单机部署无法水平扩展；如需多实例，必须替换索引与存储适配器（见 ADR-0002 / 演进路线）。

---

## 3. 能源效率（Energy Efficiency）

**目标**：在保证检索质量的前提下，降低单位请求的 CPU 工作量与重复计算。

### 3.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 用户连续检索 / 批量入库 |
| 刺激 | 1000 次查询、100 段视频入库 |
| 制品 | 编码器、索引、任务队列 |
| 环境 | 单核/多核 CPU，无 GPU |
| 响应 | 复用已计算特征与查询结果，限制每次请求的计算量 |
| 响应度量 | CPU 秒/查询、估算焦耳/查询、入库 CPU 秒/分钟视频 |

### 3.2 战术与实现

| 战术 | 实现 | 效果 |
|---|---|---|
| **离线预计算** | 入库时一次性抽帧并保存 589 维特征（`features/*.npz`）；检索不再解码视频 | 检索路径无视频解码 |
| **元数据预计算** | 标题向量随索引构建一次计算并持久化；查询不重复编码标题 | 查询路径无文本编码；重建 +8s/157 段 |
| **CLIP 离线化** | Chinese-CLIP 图像塔只在 `build_clip_index.py` 中跑一次；查询只用 42 维概念投影 | 查询无 ONNX 推理；157 段建索引 126s |
| **文本抽取资源上限** | ASR 只处理前 `text_max_seconds`（默认 120s）；OCR 只处理 4 个关键帧 | 单段文本任务约 4–8s，可后台取消 |
| **控制采样率** | 每视频默认 16 帧（对照实验显示 8→16 提升留出 Recall@5），可用 `VIDSCOPE_FRAMES` 调低到 4/8 | 抽帧与编码成本近似线性下降 |
| **限制事件响应** | 精排只对 `candidate_k`（默认 20）个候选做帧级计算 | 避免全库帧级扫描 |
| **缓存** | `TTLCache`：相同查询 + 相同索引版本 + 相同反馈直接命中；索引版本变化自动失效 | 重复查询 CPU ≈ 0 |
| **提高资源效率** | NumPy 矩阵乘代替 Python 循环；PCA 把 589 维降到 128 维 | 见实验 C：两个数量级加速 |
| **空闲退避** | worker 无任务时 `wait(poll_interval=0.4s)`，不做忙等 | 空载 CPU 接近 0 |
| **小模型** | 双编码器仅 ~3MB、单次查询 < 1ms；无 GPU、无外部推理服务 | 无待机功耗与网络能耗 |
| **指标可观测** | `search_cpu_seconds`、`search_energy_joules`（CPU 秒 × 15W 估算） | 可对比不同配置 |

**验证**：`scripts/evaluate.py` 输出每查询 CPU 毫秒与焦耳估算；
候选集 5/10/20/40 的能耗—质量曲线见 `experiments/figures/candidate_sweep.png`。

**权衡**：降低帧数或候选数会损失召回；系统把这两个参数暴露为配置，
默认值基于对照实验选取（16 帧、20 候选）；8 帧配置仍可通过环境变量复现。

---

## 4. 可集成性（Integrability / Interoperability）

**目标**：外部系统能以稳定契约发现、调用并消费本系统的能力，而不需要了解内部实现。

### 4.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 外部标注工具 / 课程评测脚本 |
| 刺激 | 需要拉取视频清单、发起检索、订阅任务完成事件 |
| 制品 | HTTP API、事件、数据导出 |
| 环境 | 运行时 |
| 响应 | 通过 OpenAPI 发现接口；JSON 请求/响应；任务事件回调 |
| 响应度量 | 新集成方 ≤ 30 分钟完成首个检索调用；错误可被程序化处理 |

### 4.2 战术与实现

| 战术 | 实现 |
|---|---|
| **Locate（服务发现）** | `/api/openapi.json`、`/api/docs` 自描述；稳定资源路径 `/api/videos`、`/api/search` |
| **Tailor Interface（接口裁剪）** | 上传接口与离线导入脚本共用 `IngestService`；检索支持 `mode`、`alpha`、`k` 参数 |
| **统一错误契约** | 所有错误返回 `{error:{code,message,hint,details}}`；`tests/integration/test_api.py` 覆盖 |
| **稳定标识** | `vid_*` / `job_*` 前缀 + 随机后缀；视频内容以 SHA-256 去重 |
| **事件通知** | `EventBus` 发布 `job.queued/completed/failed`、`video.ready`；可选 Webhook |
| **数据导出** | `GET /api/videos/export` 输出 JSON 清单；`data/corpus/manifest.json` 为导入格式 |
| **跨域受控** | `VIDSCOPE_CORS_ORIGINS` 白名单，默认同源 |
| **编码器 SPI** | `EncoderPort` 定义 `encode_video/encode_frames/encode_query/explain`，可替换实现 |

**验证**：`/api/docs` 可直接调试；`tests/integration/test_api.py` 验证错误信封与资源契约。

**权衡**：Webhook 只投递一次、失败仅记日志（避免重试风暴）；需要强可靠投递时应引入正式消息队列。

---

## 5. 可修改性（Modifiability）

**目标**：替换模型、增加概念、调整检索策略时，改动局限在少数模块，且不破坏其他质量属性。

### 5.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 开发者 |
| 刺激 | 用新的编码器替换本地双编码器；新增 10 个概念；调整 α |
| 制品 | 源码 / 配置 |
| 环境 | 设计时 |
| 响应 | 只改适配器或数据文件；测试仍通过 |
| 响应度量 | 单点修改 ≤ 3 个文件；无跨层修改 |

### 5.2 战术与实现

| 战术 | 实现 |
|---|---|
| **Encapsulate（封装）** | `EncoderPort`、`VectorIndexPort`、仓储类；上层只依赖接口 |
| **Restrict Dependencies（限制依赖）** | 分层：`api → services → domain`；领域层不 import 框架/数据库/OpenCV |
| **Use an Intermediary（中介）** | `container.py` 是唯一装配点；服务之间通过构造注入协作 |
| **Abstract Common Services（抽象公共服务）** | 媒体处理、特征提取、错误处理、指标统一实现 |
| **Split Module（拆分模块）** | API / 服务 / 领域 / 适配器 / 核心横切各自独立 |
| **Increase Cohesion（提高内聚）** | 检索职责集中在 `RetrievalService`，入库集中在 `IngestService` |
| **Defer Binding（延迟绑定）** | 编码器注册表、环境变量、概念词典 JSON、α 运行时可调 |
| **单一事实来源** | 概念只在 `backend/encoder/data/concepts.json` 定义一次，UI/训练/检索共用 |

**验证**：`tests/unit/test_text.py` 直接针对词典；替换编码器只需实现 Protocol 并在
`encoder/registry.py` 注册（ADR-0003）。

**权衡**：端口与依赖注入带来少量间接层；在课程规模下可读性收益大于运行时开销。

---

## 6. 性能（Performance）

**目标**：在 100 段量级视频库上，Top-8 检索 P95 控制在百毫秒级；上传不阻塞交互。

### 6.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 用户 |
| 刺激 | 输入自然语言查询 |
| 制品 | 检索服务 |
| 环境 | 正常运行，索引已加载 |
| 响应 | 返回 Top-K 与解释 |
| 响应度量 | P50 < 50ms，P95 < 200ms；上传接口 < 100ms 返回 202 |

### 6.2 战术与实现

| 战术 | 实现 |
|---|---|
| **两阶段检索** | 视频级内积粗排 Top-N → 候选帧级精排；避免全库帧级计算 |
| **Increase Resource Efficiency** | NumPy 矩阵乘、PCA 降维、`np.argpartition` 思路（排序在 84 段规模足够快） |
| **标题信号预计算** | 索引构建时把视频标题投影到 42 维概念空间并随索引持久化；查询只多一次 N×C 矩阵乘 | 检索 P50 仅 +0.05ms；留出 Hit@1 0.423→0.775（标题描述性语料） |
| **信号权重可配** | `VIDSCOPE_TEXT_WEIGHT` / `VIDSCOPE_MANUAL_TAG_WEIGHT`，设为 0 即退化为纯视觉 | 一次配置即可做 A/B；无需改代码 |
| **Bound Execution Times** | `candidate_k` 上限、`max_top_k`、查询长度上限 |
| **Cache** | 查询 TTL 缓存；索引版本 + 反馈签名作为键的一部分 |
| **Increase Concurrency** | FastAPI 线程池 + `uvicorn` 异步；入库在后台 worker 执行 |
| **Reduce Overhead** | 索引常驻内存；GZip 压缩 JSON；缩略图浏览器缓存 |
| **Limit Event Response** | 上传立即返回 202，处理进度通过轮询获取 |
| **Measure** | `search_latency_seconds` 直方图、`/metrics`、系统页 P50/P95；标题/标签/CLIP 权重暴露在 `/api/system/stats` |

**验证**：`experiments/results/eval.json` 对比纯视觉 / 视觉+标题 / 单阶段与不同 α；
标题信号把留出 Hit@1 从 0.423 提升到 0.775，代价是查询 +0.05ms、索引重建 +8s。
`experiments/figures/quality_by_mode.png`、`alpha_sweep.png`。

**权衡**：两阶段增加约一次候选帧矩阵乘；当 `candidate_k` 增大时延迟上升，
但召回可能提高，曲线用于选型。

---

## 7. 安全性（Security）

**目标**：抵御未授权访问、恶意上传、路径穿越、请求洪泛；对敏感操作留痕。

### 7.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 外部攻击者 / 误操作脚本 |
| 刺激 | 上传伪装成 MP4 的可执行文件；构造 `../` 路径；高频调用检索 |
| 制品 | 上传接口、媒体接口、检索接口 |
| 环境 | 正常运行 |
| 响应 | 拒绝并返回结构化错误；记录审计；限流 |
| 响应度量 | 恶意请求 100% 被拒；正常请求不受影响；审计可追溯 |

### 7.2 战术与实现

| 战术 | 实现 |
|---|---|
| **Identify Actors** | 请求 ID、客户端 IP / `X-Forwarded-For`、审计日志 `actor` |
| **Authenticate Actors** | 可选 `X-API-Key` 保护所有写操作（上传/删除/重试/反馈/维护） |
| **Authorize Actors** | 当前为单角色；写操作鉴权独立于读操作，便于后续加 RBAC |
| **Limit Access** | 令牌桶限流：检索 120/min、上传 10/min；上传大小 200MB、时长 180s |
| **Limit Exposure** | 仅暴露一个 HTTP 端口；CSP、`X-Frame-Options: DENY`、`nosniff`、`Referrer-Policy` |
| **Validate Input** | Pydantic 校验 + 扩展名白名单 + 文件头魔数 + 查询长度/K 上限 |
| **Parameterized SQL** | 所有查询使用 `?` 占位符，无字符串拼接 |
| **Path Containment** | 物理路径由服务端生成；读取前 `resolve().relative_to(data_dir)` 校验 |
| **Separate Entities** | 上传临时目录、正式媒体目录、隔离区、备份目录分离 |
| **Audit** | `audit` 表记录上传/删除/重试/反馈/重建索引 |
| **React to Attacks** | 429 + `Retry-After`；异常统一为通用 500，不泄漏堆栈 |
| **No External Calls** | 运行时不访问公网；无密钥、无第三方 SDK |

**验证**：`tests/integration/test_api.py` 覆盖未知扩展名、错误魔数、路径穿越、参数校验；
`tests/unit/test_security.py` 覆盖令牌桶；浏览器响应头由中间件统一注入。

**权衡**：本地演示默认不启用 API Key（易用性优先），生产环境通过
`VIDSCOPE_API_KEY` 开启；TLS 由反向代理终止（本仓库不内置证书管理）。

---

## 8. 防护性（Safety / Protection）

**目标**：避免系统进入造成数据损坏、资源耗尽或隐私泄露的状态；故障时限制损害并恢复。

> 与"安全性"的区别：安全针对**恶意行为**，防护针对**非恶意但危险的状态**（损坏文件、磁盘满、
> 恶意构造的数据文件、意外删除）。

### 8.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 损坏的视频 / 手工替换的索引文件 / 磁盘空间不足 |
| 刺激 | 上传截断的 MP4；把 `.npz` 替换为带 pickle 的恶意文件 |
| 制品 | 媒体解析、索引加载、存储 |
| 环境 | 正常运行 |
| 响应 | 拒绝解析、隔离文件、保留原索引、发出告警 |
| 响应度量 | 0 次代码执行；0 次数据覆盖；可人工恢复 |

### 8.2 战术与实现

| 战术 | 实现 |
|---|---|
| **沙箱化解析** | 媒体解析只通过 OpenCV；失败即抛 `UnsafeMediaError`，不执行任何外部命令 |
| **资源上限** | 上传大小、时长、查询长度、K、候选数、抽帧数均有硬上限 |
| **完整性校验** | 视频 SHA-256 内容寻址；索引文件 SHA-256 校验；特征文件形状校验 |
| **安全反序列化** | `np.load(..., allow_pickle=False)`，杜绝 pickle 反序列化执行代码 |
| **文本数据最小化** | 只保存提取后的文本/时间戳；删除视频时同步删除 `data/text/{id}.json`；不写日志正文 | 降低隐私与残留风险 |
| **元数据最小化** | 标题截断 200 字符，仅作为数据编码；不执行、不拼接查询、不入日志正文 |
| **原子写** | 索引/特征先写临时文件再 `os.replace`；数据库事务 |
| **隔离区** | 校验失败的文件移入 `data/quarantine/` 并写原因，不进入正式库 |
| **备份** | 索引保留最近 3 份；SQLite 支持 `/api/system/maintenance/backup` |
| **失败安全默认值** | 模型缺失 → 503；索引为空 → 空结果 + 提示；精排异常 → 降级 |
| **隐私** | 所有视频、特征、查询都在本机处理，无外部上传 |
| **可恢复** | 删除视频会同步清理特征/缩略图并重建索引；重试接口可重新排队 |

**验证**：索引校验和测试、损坏文件上传测试、`allow_pickle=False`、
quarantine 目录与审计记录。

**权衡**：隔离区不会自动清理，需要运维定期处理；备份只覆盖索引与数据库，媒体文件依赖文件系统快照。

---

## 9. 可测试性（Testability）

**目标**：新增/修改模块时，能在隔离环境中快速、确定性地验证行为。

### 9.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 开发者 |
| 刺激 | 修改融合公式或上传校验 |
| 制品 | 单元/集成测试 |
| 环境 | 开发时 |
| 响应 | 运行测试，快速定位失败 |
| 响应度量 | 全量测试 < 2 分钟；失败信息定位到具体行为 |

### 9.2 战术与实现

| 战术 | 实现 |
|---|---|
| **Specialized Interfaces** | `EncoderPort`、仓储类、`ModelProvider` 均可替换；服务通过构造注入 |
| **Localize State Storage** | 所有状态在 `data_dir` 下；测试用临时目录完全隔离 |
| **Sandbox** | `TestClient` 启动真实生命周期；每个测试独立数据库与索引 |
| **Record / Playback** | 特征持久化为 `.npz`，训练/索引重建可离线重放 |
| **Executable Assertions** | Pydantic 校验、特征形状断言、索引形状检查 |
| **Limit Non-determinism** | 特征提取纯确定性；固定随机种子；无隐式全局状态 |
| **Limit Structural Complexity** | 分层 + 无循环依赖；模块职责单一 |
| **可观测** | `/metrics`、结构化日志、请求 ID，失败可定位 |

**验证**：`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q` → 79 passed；
覆盖文本匹配、特征形状/确定性、索引校验、限流、上传全链路、任务重试与恢复。

**权衡**：未做浏览器端 E2E（Playwright）与真实 GPU 环境测试；前端逻辑以手工验收为主。

---

## 10. 易用性（Usability）

**目标**：新用户无需阅读文档即可完成检索；错误可理解、可恢复；界面简洁、可访问。

### 10.1 场景

| 维度 | 内容 |
|---|---|
| 刺激源 | 首次使用者 |
| 刺激 | 打开首页，想找"海边日落" |
| 制品 | Web 界面 |
| 环境 | 运行时 |
| 响应 | 通过示例或输入完成检索，理解结果排序依据 |
| 响应度量 | ≤ 2 分钟完成首次成功检索；无需培训 |

### 10.2 战术与实现

| 战术 | 实现 |
|---|---|
| **Support User Initiative — Cancel** | 任务可取消 `POST /api/jobs/{id}/cancel`，worker 协作式检查 |
| **Support User Initiative — Restore** | 查询写入 URL（`?q=`），刷新/分享可恢复；删除有二次确认 |
| **Support User Initiative — Retry** | 失败视频可一键重试 |
| **Support User Initiative — Correct** | 视频库可直接编辑人工标签；检索按标签重合度加权，纠错即时生效，无需重训/重建索引 |
| **Support System Initiative — Task Model** | 示例查询分组（场景/动作/主体）、输入提示、空状态引导 |
| **Support System Initiative — System Model** | 顶部状态灯、任务进度、索引版本、延迟、缓存命中、系统页 |
| **可解释结果** | 每个结果展示命中概念、分数、最佳匹配时刻，可跳转播放 |
| **渐进披露** | 高级参数（模式/K/α）折叠，不干扰主流程 |
| **错误可行动** | 统一 `hint` 字段；503 提示"先训练模型"；上传失败说明原因 |
| **可访问性** | 语义化标签、`aria-live`、键盘 `/` 聚焦、可见 focus ring、减少动效偏好 |
| **响应式 / 深色模式** | 移动端单列；`prefers-color-scheme` 自动切换 |
| **降低认知负担** | 单一强调色、清晰层级、克制动效、中英混排友好 |

**验证**：把一段瑜伽视频人工标为 badminton，查询"打羽毛球"的排名从 21 → 3；清除后回到 21
（`PUT /api/videos/{id}/tags`）。这证明"可纠正"不依赖模型重训。

手工走查首页 → 示例 → 结果 → 播放 → 反馈 → 上传 → 库 → 系统页；
`tests/integration/test_api.py::test_ui_pages_render` 保证页面可渲染。

**权衡**：未做多用户个性化与多语言切换（界面中文为主，检索支持中英文）。

---

## 11. 战术之间的交互与副作用

课程 PPT 第 13 章强调"每个战术都有代价"。本系统的主要交互：

| 交互 | 表现 | 处理 |
|---|---|---|
| 缓存 ↔ 一致性 | 用户反馈改变排序，但缓存可能返回旧结果 | 缓存键包含反馈签名与索引版本，反馈后自动失效 |
| 安全 ↔ 易用 | API Key 增加调用成本 | 默认关闭，生产环境开启；文档给出示例 |
| 性能 ↔ 能源 | 精排候选越多越准也越耗能 | `candidate_k` 可调，实验给出曲线 |
| 可用性 ↔ 资源 | 重试与备份占用磁盘/CPU | 重试上限 3 次、备份保留 3 份、隔离区人工清理 |
| 可测试性 ↔ 性能 | 端口与依赖注入带来间接层 | Python 动态派发开销可忽略；换来可替换性 |
| 可修改性 ↔ 一致性 | 概念词典单点修改影响训练/检索/UI | 词典版本化，训练与索引绑定模型版本 |

## 12. 与课程战术清单的对应

| 课程战术 | 本项目落点 |
|---|---|
| Ping/Echo | `/health/live` |
| Heartbeat / Timestamp | 任务心跳、`heartbeat_at`、`recover_stale` |
| Condition Monitoring | `/health/ready` 综合检查 |
| Retry | 指数退避重试 |
| Rollback | 索引原子替换 + 备份 |
| Degradation | 精排失败退回粗排 |
| Reconfiguration | 模型热加载、索引自愈 |
| Removal From Service | 失败视频移出索引 |
| Transactions | SQLite WAL + `BEGIN IMMEDIATE` |
| Encapsulate / Restrict Dependencies / Intermediary | 端口、分层、组合根 |
| Abstract Common Services | 媒体/特征/错误/指标统一实现 |
| Defer Binding | 注册表、环境变量、词典、运行时参数 |
| Manage Sampling Rate | 每视频 16 帧、可配 |
| Limit Event Response | 候选集上限、上传异步化 |
| Bound Execution Times | K、查询长度、候选数上限 |
| Reduce Overhead / Increase Resource Efficiency | NumPy、PCA、内存索引 |
| Cache | 查询 TTL 缓存 |
| Increase Concurrency | 线程池 + 异步 API |
| Identify / Authenticate / Authorize Actors | 请求 ID、API Key |
| Limit Access / Limit Exposure | 限流、上传上限、单一入口、安全头 |
| Separate Entities | 临时/正式/隔离/备份目录分离 |
| Audit | 审计表 |
| Revoke / Inform | 429、结构化错误、日志 |
| Specialized Interfaces | 编码器/仓储/索引端口 |
| Localize State Storage | 统一 data_dir |
| Sandbox | 临时目录 + TestClient |
| Record/Playback | 特征文件重放 |
| Executable Assertions | 校验与形状断言 |
| Limit Non-determinism | 确定性特征、固定种子 |
| Cancel / Restore / Retry | 取消、URL 状态、重试 |
| Maintain Task/System Model | 示例、进度、状态灯、系统页 |