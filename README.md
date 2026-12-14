# 视界 VidScope

2026-12-14：[当前课程报告与架构分析](docs/REPORT.md)已按真实 OpenCLIP、中英文检索与最新测试更新；不沿用旧概念模型的准确率和四人分工。成员学号与最终提交 Word 不随代码公开。

2026-12-11：[本地上传处理、项目环境与模型准备说明](docs/LOCAL_VIDEO_PROCESSING.md)。真实后端地址为 `http://127.0.0.1:8000`，3217 端口仅用于模拟界面。

2026-12-08 代码补齐：[各成员完成情况、离线演示及剩余验收](docs/OFFLINE_CODE_HANDOFF.md)。可先在 frontend 运行 npm run demo 查看明确标记的模拟界面；真实 API/模型环境仍待准备。

当前版本（2026-12-11）：默认采用 **OpenCLIP ViT-B/32 + Vue3**，本机已有真实视频库与本地模型。中文查询使用 **OPUS-MT 本地中译英**，英文直接检索；不需要付费 API，也不需要重新处理现有视频。准备步骤见 [中英文检索](docs/BILINGUAL_SEARCH.md)、[本地上传与视频处理](docs/LOCAL_VIDEO_PROCESSING.md) 和 [OpenCLIP 与 Vue3 交接说明](docs/OPENCLIP_VUE3.md)。OpenCLIP 模式不再训练下面描述的概念模型。

下方原介绍、实验数字和旧 setup 步骤保留为 **legacy local 模式历史记录**，不代表新 OpenCLIP 路线的效果或最新启动步骤；不要用旧指标作为新模型验收依据。

成员 A 检索补充：独立运行 `python -m scripts.compare_retrieval`，使用随机 512 维特征验证单阶段/两阶段流程，不下载数据或模型。与原 OpenCLIP 方案的差异、接口和各组员衔接见 [组长 A 检查与衔接说明](docs/LEADER_A_HANDOFF.md)。原 README 中的实验数字来自仓库历史记录，本次算法调整后需要重新评测。

**用一句自然语言，检索本地视频库。**
轻量、可解释、完全离线：默认不接入云端 API 或生成式 LLM；可选本地 CLIP 增强。

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688)
![Model](https://img.shields.io/badge/model-3.1MB%20CPU-7c3aed)
![Tests](https://img.shields.io/badge/tests-79%20passed-16a34a)

> 软件体系架构课程大作业。目标不是堆模型，而是把"检索"做成一个可运行、可评估、
> 每个质量属性都有对应战术与证据的软件系统。

---

## 1. 它是什么

- **输入**：中文或英文描述，例如"海边日落""a person playing badminton""夜晚的城市车流"。
- **输出**：Top-K 视频卡片，附带命中概念、相似度、最佳匹配时刻；点击即可跳转到那一帧。
- **检索方式**：视频级概念向量粗排 → 候选帧级精排 → 线性融合；再叠加标题、人工标签、CLIP 视觉信号；用户反馈可在线调整排序。
- **文本提取**：可选离线 OCR（RapidOCR）+ ASR（Vosk），把画面文字/口播变成文本信号；可逐视频触发，不阻塞入库。
- **CLIP 增强**：可选本地 Chinese-CLIP 图像塔（ONNX）+ 在语料上训练的线性概念投影；查询只多一次 42 维内积。
- **界面**：三页——检索、视频库、系统/质量属性面板。无前端构建步骤，深色模式自适应。
- **可纠正**：自动标签错了，可以在视频库里人工改标签；检索排序**即时生效**，不需要重训或重建索引。

### 不做什么

- 不调用 OpenAI / Claude 等 LLM，不调用云端 embedding 或向量数据库；
- 不把大模型作为唯一路径：默认仍是本地可训练双编码器；
- 可选本地 Chinese-CLIP / Vosk / RapidOCR（ONNX/离线），不联网、不依赖 GPU，缺失时自动降级；
- 不做微服务、Kubernetes、消息队列。

语义能力来自**本地可训练的双编码器**：

```
帧 → 手工视觉特征（颜色 / 多尺度方向能量 / 纹理 / 运动 / 构图 / 显著性）→ PCA → 概念分布
查询 → 双语概念词典 + 字符 n-gram 岭回归 → 概念分布
                   两者在 42 维概念空间中比较
```

基础模型约 **3.1 MB**，CPU 单次检索约 **2 ms**，训练在秒级完成。
可选组件：Chinese-CLIP 图像塔约 **330 MB**（文本塔未用于查询）、Vosk 中文小模型约 **66 MB**、RapidOCR 约 **15 MB**；
它们只在构建离线索引/文本提取时使用，查询路径不跑重型模型。

---

## 2. 快速开始

```bash
# 1) 安装依赖
python3 -m pip install -r requirements.txt

# 2) 首次准备：抓取演示语料（Mixkit，约 180MB）→ 导入 → 训练 → 建索引
./run.sh setup
# 网络慢时可先跑小样本：VIDSCOPE_PER_CONCEPT=2 ./run.sh setup

# 3) 启动
./run.sh
# 打开 http://127.0.0.1:8000
```

已有 `data/` 时可直接 `./run.sh`；若模型缺失，系统会在健康检查中提示，
检索接口返回 503 并给出修复命令。

> 队友首次 clone 的完整步骤、数据/模型为什么不进 Git、常见问题，见
> **[docs/COLLABORATION.md](docs/COLLABORATION.md)**。

手动分步：

```bash
python scripts/fetch_corpus.py --per-concept 6 --resolution 360
VIDSCOPE_FRAMES=16 python scripts/import_corpus.py
python scripts/train_model.py --cv
python scripts/reindex.py
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

> 也可直接上传自己的视频（MP4/MOV/MKV/WEBM/AVI），系统会自动抽帧、编码、入库。
> 新视频的自动打标效果取决于它与语料概念的接近程度。

启用 OCR/ASR/CLIP（可选）：

```bash
python3 -m pip install -r requirements-optional.txt
python3 scripts/fetch_optional_models.py --all
python3 scripts/build_clip_index.py --frames 4
python3 scripts/train_clip_projection.py
# 重启服务；视频库卡片上的“文本”按钮触发 OCR/ASR
```

模型缺失时系统仍可启动：`/health/ready` 的 `text`/`clip` 字段会显示 `available: false`，
检索自动跳过对应信号。

---

## 3. 界面

| 页面 | 内容 |
|---|---|
| **检索** | 大搜索框、示例查询、查询理解、结果卡片、分数来源解释、播放弹窗 + 相似视频、反馈按钮 |
| **视频库** | 状态筛选、自动标注概念、**人工标签纠错**、处理进度、失败重试、删除、播放 |
| **系统** | 健康检查、P50/P95、缓存命中、能耗代理指标、索引/模型信息、任务与审计日志、重建索引 |

设计约束：单一强调色、清晰层级、克制动效、语义化标签、键盘 `/` 聚焦、
`aria-live` 结果区、移动端单列、`prefers-color-scheme` 深色模式。

---

## 4. 质量属性与战术

十项质量属性均有对应场景、战术、代码位置与验证证据，详见 **[docs/TACTICS.md](docs/TACTICS.md)**。

| 质量属性 | 代表战术 | 落点 |
|---|---|---|
| 可用性 | 心跳、条件监控、重试、回滚、降级、重新配置 | 任务队列 / 索引原子替换 / 健康探针 / 缺标题退化 |
| 可部署性 | 单命令、零外部服务、配置外置、容器化 | `run.sh` / Dockerfile / 环境变量 |
| 能源效率 | 预计算、缓存、采样率、候选上限、空闲退避 | 特征缓存 / TTL 缓存 / 16 帧可调 |
| 可集成性 | OpenAPI、统一错误信封、事件、编码器 SPI | `/api/docs` / EventBus / `EncoderPort` |
| 可修改性 | 封装、限制依赖、中介、延迟绑定 | 六边形架构 / 组合根 / 概念词典 |
| 性能 | 两阶段、向量化、缓存、异步、标题预计算 | 检索流水线 / 索引中的标题向量 |
| 安全性 | 认证授权、限制访问/暴露面、审计 | API Key / 限流 / CSP / 审计表 |
| 防护性 | 沙箱解析、资源上限、完整性校验、隔离 | `allow_pickle=False` / SHA-256 / quarantine |
| 可测试性 | 端口注入、沙箱、确定性、记录回放 | 79 项测试 / 临时目录 / 特征持久化 |
| 易用性 | 取消/重试/恢复、任务与系统模型 | 进度、示例、解释、URL 状态 |

---

## 5. 评测摘要

详细报告：[docs/EVALUATION.md](docs/EVALUATION.md)。

| 指标 | 数值 |
|---|---|
| 语料 | 157 段视频 / 28 概念 / 56 条中英文查询 |
| **留出 Hit@1（5 折）· 纯视觉** | **0.423** |
| **留出 Hit@1（5 折）· 视觉+标题** | **0.775** |
| **留出 Hit@1（5 折）· 视觉+标题+CLIP** | **0.816** |
| 留出 Recall@5 · 三种配置 | 0.564 / 0.887 / 0.900 |
| 留出 mAP@10 · 三种配置 | 0.454 / 0.797 / 0.828 |
| 已见语料 Hit@1（默认 α=0.55） | 0.946 / 0.946 / 0.946 |
| 已见语料 Recall@5（+标题+CLIP） | 0.838 |
| 两阶段 vs 单阶段 Recall@5 | 0.838 vs 0.838 |
| 检索 P50 / P95 | 3.1 ms / 3.9 ms |
| 单段入库（16 帧） | 平均 466 ms |
| 估算能耗 | 约 0.047 J/次检索 |
| 自动化测试 | 79 passed |

**诚实说明**：部署模型在全部语料上训练，演示结果只能当上界；真正的泛化指标是留出评估。
2026-12-05 检索核心改为 L2 归一化 + 候选并集 + 标题置信门后，已见语料 Hit@1 从此前的
1.000 回落到 0.946，**旧 README 的 0.982/1.000 不能与新版本直接比较**；纯视觉在 α=0.9 时
仍为 0.964，当前默认 α=0.55 更偏向 Recall@5。
纯视觉 0.423 → 标题 0.775 → 视觉+标题+CLIP 0.816。标题收益是"标题质量较好"时的上界；
CLIP 收益来自图像塔 + 在训练折上拟合的概念投影，不读测试标签。OCR/ASR 在静音语料上无法贡献，
对 B 站/抖音这类有口播/字幕的内容才有意义，且 Vosk 小模型识别质量有限。

B 站 7 段已下载视频复测（5 个概念）：纯视觉 Hit@1 0.200、CLIP 0.800、标题 1.000。
标题由上传者撰写，1.000 是乐观上界；CLIP 的 0.800 更能代表视觉侧的跨域改善。

![quality](experiments/figures/quality_by_mode.png)

---

## 6. 目录结构

```
video-search/
├── backend/
│   ├── main.py              # 应用工厂 / 中间件 / 生命周期
│   ├── container.py         # 组合根（唯一装配点）
│   ├── config.py            # 环境变量配置
│   ├── api/                 # HTTP 适配器
│   ├── services/            # 检索、入库、任务、索引、媒体、系统
│   ├── domain/              # 领域模型与 API schema
│   ├── encoder/             # 视觉特征、文本词典、双编码器、训练组件
│   ├── repository/          # SQLite、索引持久化、审计、反馈
│   └── core/                # 日志、错误、指标、安全、缓存、时钟
├── frontend/                # Jinja2 模板 + 原生 JS + CSS
├── scripts/                 # 抓取/导入/训练/重建/评测/重抽特征
├── tests/                   # 79 项单元与集成测试
├── experiments/             # 查询集、脚本产出、图表
├── docs/                    # 架构、战术、场景、评测、部署、协作、ADR、报告
├── tools/                   # 可复用的质量属性战术模板
├── .github/workflows/       # CI：只跑测试，不下载数据
└── data/                    # 视频、特征、索引、模型、数据库（运行产物）
```

---

## 7. 常用命令

```bash
make install        # 安装依赖
make fetch          # 抓取演示语料
make import         # 导入并抽取特征
make train          # 训练 + 留一交叉验证
make reindex        # 重建索引
make serve          # 启动
make test           # 运行测试
make eval           # 复现评测并生成图表
make docker         # 容器启动
```

环境变量见 [.env.example](.env.example) 与 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

---

## 8. 接入外部视频（含 B 站）

系统接受任何本地视频（MP4/MOV/MKV/WEBM/AVI）。B 站只作为**数据准备阶段的可选工具**，
运行时不联网、不依赖 yt-dlp：

```bash
pip install yt-dlp                      # 仅数据准备需要
python scripts/fetch_bilibili.py --keyword "羽毛球" --limit 3 --tags badminton
python scripts/import_corpus.py --manifest data/external/bilibili/manifest.json
python scripts/train_model.py --cv
python scripts/reindex.py
```

实测（7 段 B 站视频）：零标注时自动标签 0/7 正确、仅 2/7 进入对应查询前 10；
人工标注 + 重训后 **6/7 标签正确、7/7 进入前 10（2–8 名）**。
完整数据与合规说明见 [B 站接入实验](experiments/results/bilibili_test.md)。

补充：把 4 段 B 站视频截短到 15 秒并不会改善自动标签（仍 4/4 错误，排名在噪声范围），
说明瓶颈是视觉域偏移与缺少 OCR/ASR/元数据，而不是视频时长
（见 [15 秒截短对照](experiments/results/bilibili_short_test.md)）。

加载已下载的 B 站测试集（7 段，含概念标签）：

```bash
make bili        # 导入 → 重训 → 建索引；随后在 /system 点“重建索引”或重启服务
```

> 版权提示：B 站视频仅限本地课程测试，请勿随代码仓库或报告分发，也不要绕过登录/付费/DRM。

## 9. API

完整文档：`/api/docs`（运行后）。核心端点：

```bash
curl "http://127.0.0.1:8000/api/search?q=海边日落&k=8"
curl -F "file=@demo.mp4;type=video/mp4" http://127.0.0.1:8000/api/videos
curl -X PUT -H "Content-Type: application/json" \
     -d '{"concepts":["badminton","sport"]}' \
     http://127.0.0.1:8000/api/videos/vid_xxx/tags
curl http://127.0.0.1:8000/api/jobs/job_xxx
curl http://127.0.0.1:8000/api/system/stats
```

统一错误信封 `{error:{code,message,hint}}`；`/health/live`、`/health/ready`、`/metrics` 可用于探针与监控。

---

## 10. 测试

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q
```

覆盖：文本匹配、特征形状/确定性、索引校验、限流、上传全链路、去重、路径穿越、
任务重试、心跳恢复、健康检查、页面渲染。

> 说明：某些环境安装了与 pytest 9 不兼容的第三方插件（如 ROS 的 `launch_testing`），
> 因此测试命令禁用插件自动加载。

---

## 11. 已知限制

1. **开放域能力有限**：概念空间只有 42 个概念；超出词典的描述依赖字符 n-gram 兜底。
2. **视觉表征是手工特征**：细粒度动作（羽毛球/网球）容易混淆；留出 Hit@1 42%。
3. **单机架构**：不支持多实例与水平扩展；数据量 >10 万需替换索引适配器。
4. **自动打标依赖语料分布**：与演示语料差异大的新视频，标签可能不准。
5. **未做浏览器 E2E 与压力测试**：前端以手工验收为主。
6. **外部平台内容存在域偏移**：B 站等用户内容直接接入可检索，但自动标注与排序会明显下降；
   少量标注重训后可恢复（见 [B 站接入实验](experiments/results/bilibili_test.md)）。

这些问题在 [docs/EVALUATION.md](docs/EVALUATION.md) 第 8 节与各 ADR 中有进一步讨论。

---

## 12. 课程交付对照

| 交付项 | 位置 |
|---|---|
| 完整源码 + requirements + 启动脚本 + README | 本仓库 / `run.sh` / `requirements.txt` |
| 报告 | [docs/REPORT.md](docs/REPORT.md)（含架构、战术、实验、局限） |
| 架构与战术细节 | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)、[docs/TACTICS.md](docs/TACTICS.md) |
| 质量属性场景 | [docs/QUALITY_SCENARIOS.md](docs/QUALITY_SCENARIOS.md) |
| 实验与图表 | [docs/EVALUATION.md](docs/EVALUATION.md)、`experiments/` |
| 部署与环境说明 | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |
| 协作、上传与队友拉取 | [docs/COLLABORATION.md](docs/COLLABORATION.md) |
| 演示素材 | `data/corpus/`（Mixkit License）、示例查询见首页 |
| 答辩 PPT | `deliverables/视界VidScope-答辩.pptx` |

---

## 13. 延伸阅读

- [规模化与主题概括：要不要接大模型？](docs/SCALE-TOPICS.md)
- [质量属性战术模板（可复用工作台）](tools/quality-tactics-template/README.md)
- [架构改动计划：从可检索到可解释、可扩展](docs/ARCHITECTURE-CHANGE-PLAN.md)
- [协作与 GitHub 使用指南](docs/COLLABORATION.md)

## 14. 许可与致谢

- 代码：课程作业用途。
- 演示视频：[Mixkit](https://mixkit.co/) 免费素材（Mixkit License），逐条来源见
  `data/corpus/manifest.json`。
- 架构战术命名参考 Bass、Clements、Kazman《Software Architecture in Practice》与课程课件。
