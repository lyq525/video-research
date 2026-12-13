# 代码补齐与待验收事项

> 2026-12-11 更新：已获授权准备项目运行依赖与本地 OpenCLIP 权重，常规 HTTP/安全/真实 FAISS 测试及真实 GPU 模型上传检索验收已通过。当前运行方式见 [本地视频处理说明](LOCAL_VIDEO_PROCESSING.md)。以下保留为 12 月 8 日离线阶段记录。

更新：2026-12-08。依据桌面《AI视频语义检索系统_六人小组任务分工.docx》。本次尽量完成可离线开发的代码，真实 API、模型环境和数据验收后置。本轮修改在本地，未提交或推送。

## 各成员现在可以接什么

- **A 检索与架构**：已有独立检索核心、FAISS/NumPy 适配、单/两阶段开关、默认 Top20、max 帧相似度及 0.4/0.6 融合。补齐持久化 FAISS 复用、删除后的 ID 映射、冷启动、版本与边界测试；原命令行入口仍可用。待真实 FAISS 和真实编码联调后签验收。
- **B 编码与抽帧**：已有本地 OpenCLIP 适配、8 帧 RGB、推理模式、512 维 float32/L2 缓存和模型指纹，沿用现有批量导入/重新抽取流程。模拟编码器及合成视频链路已测试。没有安装 OpenCLIP、下载权重或处理 20 个真实视频。
- **C API**：沿用已有 FastAPI 接口、校验、错误、上传与任务服务，本轮只调整必要的搜索说明、前端资源和删除索引衔接。真实 HTTP、安全测试及 Swagger 验收暂停；本机缺 FastAPI、uvicorn、python-multipart。
- **D 存储与任务**：已有 SQLite 与持久化任务队列；新增版本化 .faiss/ID 文件、校验、可用 NPZ 回退、成对备份和显式恢复。新增并发领取、任务重启恢复、失败/取消、同进程索引读写、删至空库测试。真实 FAISS 文件序列化待补跑。
- **E 前端**：Vue3 三页面、上传/任务轮询/失败重试/删除/播放等代码已迁移；新增两种检索并排比较、删除末页回退和小屏导航修复。提供独立模拟服务，可不启动 Python/模型先看界面。真实后端联调待完成。
- **F 数据与实验**：新增严格人工正例标注格式、查询与索引导出、单/两阶段质量与延迟评估、NumPy/FAISS 性能对照、同步工作/后台队列实验、CSV/JSON 和绘图脚本。模拟流程已跑通。合法真实视频、约 50 条人工查询、真实 HTTP 上传实验、真实 FAISS 对照及报告/PPT 尚未交付。

## 与分工文档保留的差异

接口继续使用 `/api/videos`、`/api/search`、`/api/jobs/{id}`，Swagger 为 `/api/docs`。响应计时字段为 took_ms，不是文档建议的 elapsed_ms；保留旧客户端兼容。rerank=false 与 mode=single 均可关闭精排，显式 rerank 优先。K 允许 1–48，候选数至少覆盖 K；默认仍为 20。OpenCLIP 返回实际余弦融合分，不再让第一名固定显示为 100%。分数不是概率或准确率。

目录沿用仓库结构：backend/encoder/openclip.py、backend/services/media.py、backend/services/jobs.py，没有另造文档建议名称的同功能模块。缓存位于 data/features/openclip，索引位于 data/index/openclip，而不是 data/embeddings。任务状态采用 QUEUED/RUNNING/DONE/FAILED/CANCELLED，其中 QUEUED 对应文档 PENDING。后台线程默认 2 个，可设置 VIDSCOPE_WORKERS=1 按最初单线程方案运行；后台线程数不是应用进程数。

Element Plus、Axios 在原文是可选项。当前 Vue3 使用原生 fetch 与复用样式，没有引入它们。原 Jinja/JS 与 local 概念模型保留为历史兼容路径，默认系统采用 OpenCLIP；旧实验数字不沿用。

## 主要修改位置与理由

- backend/repository/faiss_store.py：不可变版本目录中一起保存 index.faiss 和 video_ids.json，指针最后发布；校验版本、维度、ID 顺序和 SHA256，最多保留 3 代，避免单独保存索引导致编号错位。
- backend/repository/index_store.py：NPZ 是特征权威来源；FAISS 缺失或损坏时从 NPZ 构建或走 NumPy。备份同时保留 NPZ 与 JSON；restore(version) 校验后生成新版本。同进程锁防止读到正在更新的文件对。
- backend/services/indexing.py、backend/api/videos.py：删除直接裁剪已有特征并生成新索引，无需加载模型；旧检索快照保持不变，重启后 ID 对齐。删除文件前先完成索引写入，避免该步骤失败时源文件已丢失。
- experiments/common.py、eval_retrieval.py、prepare_demo.py：用显式相关视频 ID 计算宏平均 Recall@1/5、Hit@1、MRR@K；校验模型指纹、未知/重复 ID、空正例、查询文本变化、validation/test 划分；重复计时含预热，保存 P50/P95。
- experiments/eval_index.py、peak_memory.py、eval_latency.py、plot_report.py：生成性能对照与原始记录；没有 FAISS 时明确跳过，图表标出模拟性质，不假设精排、FAISS 或异步一定更快。
- scripts/export_eval_snapshot.py、encode_eval_queries.py：为 F 导出一致模型的特征；查询编码是以后显式执行的步骤，本轮没有调用真实编码。已有输出拒绝覆盖。
- frontend/src/views/SearchView.vue、LibraryView.vue、style.css：并排对照、分页与小屏修复。frontend/tests/fixture-server.mjs 是独立演示服务，不进入正常启动路径。
- scripts/doctor.py、run.ps1、Makefile、CI、Dockerfile/Compose：补环境检查、Windows 入口、前端构建检查与可选模型运行库构建开关；现在没有安装后端依赖、构建容器或租服务器。

## 现在可离线复现

下面命令在仓库根目录执行，使用已经具备的依赖。run.ps1 不自动安装任何东西。doctor 只检查包/文件是否存在，不代表模型兼容或已加载。

```powershell
python -m scripts.doctor
python -m scripts.compare_retrieval --backend numpy
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -m pytest tests/unit --ignore=tests/unit/test_security.py -ra
```

本机曾有默认 pytest 临时目录访问问题；遇到时用 --basetemp 指向全新的专用测试目录。pytest 会管理该目录，不能指向已有资料。

前端依赖已按用户授权用本机缓存离线安装。在项目 frontend 中：

```powershell
npm test
npm run build
npm run demo
```

浏览器打开 http://127.0.0.1:3217。顶部黄色横幅说明这是模拟演示；查询 empty 看空结果，error 看错误状态。条目与分数均为模拟，上传不实际抽帧或保存视频，删除只影响内存，重启重置；不提供真实 Swagger/任务执行。默认没有附带视频文件，播放会缺少素材。只有自行设置 VIDSCOPE_FIXTURE_VIDEO 指向已有、浏览器可播放的测试视频，才可验证播放器。Ctrl+C 停止。

三组模拟实验（每次使用新的目录名）：

```powershell
python -m experiments.prepare_demo --output work/demo-vectors
python -m experiments.eval_retrieval --snapshot work/demo-vectors/snapshot.npz --queries work/demo-vectors/queries.npz --annotations work/demo-vectors/annotations.json --output work/retrieval-run1 --repeats 10
python -m experiments.eval_index --output work/index-run1 --sizes 100 1000 10000 --repeats 20 --memory
python -m experiments.eval_latency --output work/queue-run1 --tasks 8
python -m experiments.plot_report --summary work/retrieval-run1/summary.json --output work/retrieval-charts1
```

绘图需要已有 matplotlib；不在正常运行路径中安装。每组输出 summary.json 与 raw.csv，绘图另输出 SVG/PNG。全部实验拒绝覆盖已有结果。eval_index 的 vector_bytes 是原始向量大小；可加 --memory，让每种后端/规模在新进程中记录 process_peak_bytes。该值包含 Python/库、随机生成、归一化、建索引与一次查询的全过程，不是索引自身内存；内存子进程限定 BLAS/OpenMP 单线程，主进程延迟另测。eval_latency 测试真实 SQLite 队列配合合成 CPU 工作，不是 HTTP 上传或模型推理。小任务中队列开销可能更大，必须如实保留结果。

## F 以后接真实数据的操作

1. 准备 20 个合法视频用于联调，争取约 100 个；用数据库实际 video_id 标注约 50 条英文查询。参考 experiments/annotations.example.json，列出该查询全部已知相关视频；不要用视频类别直接替代相关性判断。划分 validation/test；只在 validation 调参。
2. B 完成相同预训练权重与特征入库后，显式运行 `python -m scripts.export_eval_snapshot --output work/real/snapshot.npz`。此命令只读已有索引，不加载编码器。
3. 环境和权重确认后再运行 `python -m scripts.encode_eval_queries --annotations data/annotations.json --output work/real/queries.npz`。这是需要真实模型的步骤，本轮未运行。修改查询文字后必须重新编码。
4. 使用 experiments.eval_retrieval，将 snapshot、queries、annotations 指向真实文件；同一批向量公平比较，固定 test 参数。输出的 synthetic 标记不替代人工数据来源审核。
5. 另行验收真实 FAISS 延迟/内存对照、HTTP 上传响应及处理总耗时。当前模拟数字和旧概念模型图表均不能作为这些结果。

snapshot NPZ 字段：video_ids (N,)、video_vecs (N,512)、frame_vecs (N,8,512)、model_version (1,)、source (1,)。
query NPZ 字段：query_ids (M,)、query_texts (M,)、query_vecs (M,512)、相同 model_version 与 source。
向量均 float32/L2；文件使用 allow_pickle=False 读取。人工标注 JSON 为 schema_version=1、source=human、queries 数组，每项 id/query/positive_ids/split。

## 存储与部署边界

OpenCLIP 备份位于 data/backups/openclip，与 legacy 分开。IndexStore.restore(version) 恢复的是检索快照，不能恢复 SQLite、视频或缩略图；这些需要完整 data 备份。没有增加自动恢复 HTTP 接口。老版本只备份 NPZ 的文件不属于可恢复完整快照。

NPZ 与 JSON 仍分两次替换，不是跨文件事务；同进程读写锁可避免中途读取，进程崩溃时校验会拒绝不匹配文件，再由操作者选完整备份恢复或重建。索引服务依靠一个应用进程持有内存快照，多应用进程/多机器并发写尚未支持或验收。文件、SQLite 和索引之间也不是一个事务，删除与上传并发仍需要真实接口压力验收。

后续短租服务器可用一个 FastAPI 应用进程、SQLite、本地权重与持久化 data 卷；Vue 构建产物同源提供。Compose 默认仅映射回环地址；需要外部访问时再配置 API Key、反向代理和 HTTPS。INSTALL_MODEL_RUNTIME=1 是以后构建时显式安装模型运行依赖的开关，不含权重；默认 0 的基础镜像没有 OpenCLIP 运行库。当前 Docker 与依赖版本组合没有实际构建/锁定验收，不能宣称开箱即用。准备独立项目环境后再测 CPU/GPU，不直接改科研环境。

## 已验证与未验证

2026-12-08：离线 Python 单元测试 **103 通过、2 跳过**；两项跳过均需要真实 FAISS。FastAPI 安全单元测试明确排除，HTTP 集成测试没有执行。新增测试涵盖人工标注校验、查询文本过期、导出防覆盖、并发任务领取、持久化状态、快照备份/恢复及无模型删除。

Vue **4 项测试通过**，生产构建通过。浏览器用独立模拟服务检查并排排序、普通搜索、空结果、503 错误；373px 视口无横向溢出，导航不再压住内容，控制台无错误。上一轮已检查上传、播放、任务/系统页等模拟交互。这些不等同于真实 FastAPI + OpenCLIP 端到端。

三组模拟实验已实际生成 CSV/JSON 与 SVG/PNG，图表已检查。FAISS 实验分支因缺库未运行。真实模型/视频准确率、CPU/CUDA 数值、完整 HTTP/安全流程、FAISS 内存对照、Docker、线上部署与正式报告/PPT 仍待后续完成。

补充验证：NumPy 在 100/1000/10000 条随机 512 维向量上，以独立 Windows 子进程记录峰值工作集，原始值保存在实验 JSON/CSV。Linux/macOS 计数分支尚未本机验证。Windows 使用 [Microsoft 定义的 PeakWorkingSetSize（字节）](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters)，Unix 分支使用 [resource.getrusage](https://docs.python.org/3/library/resource.html)。101 个 Python 源文件 AST 检查、PowerShell 入口语法检查与 git diff --check 通过。
