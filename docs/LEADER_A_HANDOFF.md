# 组长 A 检查与衔接说明

> 当前进度以 [2026-12-08 代码交接](OFFLINE_CODE_HANDOFF.md) 和 [OpenCLIP/Vue3 说明](OPENCLIP_VUE3.md) 为准。下面是初次检查记录；其中“尚无 Vue3、OpenCLIP 适配、磁盘 FAISS”等描述已由后续实现取代。

检查日期：2026 年 12 月 3 日。基线提交：36b6bcc79f6f45ae21da651dbc6aac47009055c8。

源码位于 Windows 实际桌面的 `C:\Users\xjh\Desktop\video-research`。基线工作区干净。

> 2026-12-05 后续 P0 修订：候选集改为“视觉 ∪ 标题 ∪ CLIP ∪ 标签”，标题只在视觉低置信时生效；
> Web `score` 改为本次结果最高分的相对分；默认 α 重标定为 0.55，CLIP 权重为 0.8。
> 本文件下面的“alpha 改为 0.4 / 候选外不抬升”等描述是当时快照，保留用于追溯。本次仅获取 Git 仓库源码，未安装依赖、下载模型或数据集、训练模型、启动服务、租用服务器、提交或推送远端。

## 与原实施方案和六人分工的比较

已有完整的模块化单体骨架：FastAPI 路由与组合根、视频上传/播放/缩略图、SQLite 元数据、持久化后台任务、预计算特征、NPZ 索引及校验和/备份、查询缓存、检索解释、反馈、前端页面、测试、容器配置及评估脚本。A 不需要另建一套上传、数据库或网页系统。

原方案要求 Vue 3、OpenCLIP ViT-B/32（laion2b_s34b_b79k）、OpenCV 每视频 8 帧、512 维归一化 float32 图文向量、FAISS IndexFlatIP Top20、max 帧级相似度及默认 0.4/0.6 融合。六人分工中 A 是检索算法、接口规范和集成；B 是编码与抽帧；C 是 API；D 是存储与任务；E 是前端；F 是数据与评估。

实际前端为 Jinja2 服务端模板与原生 JavaScript，没有 Vue 3 构建工程（见 ADR 0006）。核心编码器是手工视觉特征经 PCA/岭回归映射到 42 维概念空间的本地双编码器，需要训练。可选 Chinese-CLIP ONNX 图像塔再投影到概念空间，当前查询路径不等同于预训练 OpenCLIP 图文共同空间。默认抽帧数为 16，原视频/帧概念分布未做 L2 归一化。原检索是 NumPy 全量内积，`enable_faiss` 配置尚无实现。原精排融合权重为 0.55/0.45。现有 NPZ 特征缓存是原始手工视觉特征，不是原方案中 `{video, frames}` 的 CLIP 缓存。

仓库 ADR 0003 声称课程有“尽量不要接入已有的大模型”的额外要求，并以此解释改用本地双编码器。这是仓库记录，尚未核对教师最新要求；A 应优先确认该约束，再决定是否由 B 恢复 OpenCLIP。当前用户提供的原方案则明确采用预训练 OpenCLIP。

检索、API、存储、后台任务和基础界面已经存在；缺口主要是原方案的 OpenCLIP 编码链路、Vue 3 工程和真实 FAISS 环境验证。保持现方案还是迁回原方案，需要 A 与组员统一技术路线。此次保留现有编码器和页面，同时提供可复用的 512 维检索核心，避免侵入 B/E 的模块。

## A 本次完成的修改及原因

- `backend/services/reranker.py`：独立 `VectorRetriever`，支持任意共同维度（含 512）、NumPy 与已安装的 FAISS IndexFlatIP、单阶段和 max 帧精排、0.4/0.6 默认融合、候选与 Top-K 边界、空库、零查询、稳定 ID 排序、float32/L2 归一化、负相似度和补零帧处理。输入复制后归一化，不修改 B 提供的原始数组。
- `backend/services/retrieval.py`：复用该核心，结果限定在粗排候选集，先过滤未就绪/已删除 ID；校验模型版本与概念顺序；加入候选参数、精排开关和纯向量模式；缓存区分候选数、策略、纯向量模式、模型和有效 ID；`use_cache=False` 不再写缓存。相似视频也使用归一化向量。
- `backend/repository/index_store.py`：保存/加载时验证 ID 唯一性、视频/帧/时间/文本形状和有限值；同秒同数量的保存也产生独立版本，避免缓存复用旧索引。保留原 NPZ/JSON 格式，不另造存储系统。
- `backend/services/indexing.py`：文本更新采用新快照替换，避免修改正在被检索请求读取的旧快照；维度不符时明确拒绝，不再静默截断/补齐。
- 索引追加在服务尚未加载时先读取持久化快照；拒绝混合不同模型版本或概念顺序，避免换模型后出现一半新一半旧的库。
- `backend/config.py`、`.env.example`：默认 alpha 改为 0.4，范围开放到 `[0,1]`，说明已有 FAISS 开关。抽帧数仍由 B 决定，未改动 16 帧默认值。
- `backend/api/search.py`：保留 `/api/search` 路由和响应字段，新增可选 `candidate_k`、`rerank`、`pure`，说明实际候选数。旧请求继续有效。
- `backend/api/ui.py`、`frontend/templates/index.html`：只同步滑块默认权重与服务配置，并允许 0/1 端点，避免网页仍把旧值 0.55 传回后端；没有重写前端。
- `scripts/compare_retrieval.py`：无需模型的命令行验证及预计算向量比较入口，输出两种策略的 ID、行号、粗排/精排/总分和最佳帧。
- `tests/conftest.py`：将 FastAPI 导入移至 HTTP 夹具，允许核心单元测试在未安装 Web 依赖时独立执行；新增算法、服务集成和持久化回归测试，更新 API/README 文档。

归一化会改变历史分数和排序，候选外视频不再被标题/标签抬入最终结果，默认权重也改变。因此仓库旧评估 JSON、图表、README 中的召回和延迟数字不能直接代表本次版本，F 必须重新运行评估。Web 返回的 `score` 沿用原来的上限 1；各分量与最终未截断信号仍在 `signals` 中，离线向量接口返回真实融合分数。

## 独立接口与特征契约

```python
from backend.services.reranker import VectorRetriever

retriever = VectorRetriever(video_ids, video_vectors, frame_vectors, backend="auto")
single = retriever.search(query_vector, top_k=5, candidate_k=20, rerank=False)
two_stage = retriever.search(query_vector, top_k=5, candidate_k=20, rerank=True, alpha=0.4)
```

`video_ids` 是唯一非空字符串序列；视频矩阵为 `(N,D)`，帧矩阵为 `(N,T,D)`，查询为 `(D,)` 或 `(1,D)`。三者必须来自相同模型、预处理和版本。核心不绑定概念标签，因此可直接接 OpenCLIP 的 D=512 特征。B 应先归一化每帧，再平均并归一化生成视频向量；核心会再次校验和归一化。库中视频向量必须非零且有限；零帧行只表示 padding，计算 max 时忽略。帧全缺失时该视频退回粗排分数，最佳帧为 -1。零查询返回空结果；维度错、重复 ID、NaN/Inf 明确报错。

`candidate_k` 和 `top_k` 为正整数。候选数至少覆盖 Top-K 且不超过可用库大小；同分按 `video_id` 字符串排序，与数据库返回顺序无关。精排与附加分数均只作用于候选集。FAISS 仅在已安装且启用时使用；缺少时 auto 回退 NumPy，显式 `backend="faiss"` 会报缺失，绝不自动安装。索引持久化仍以 NPZ 向量及 ID 为事实来源，FAISS 对象每个内存快照构建一次；尚未单独落盘 `.faiss` 文件。FAISS 截止处出现同分时用 NumPy 处理并列，保证 ID 规则一致。

现有 `RetrievalService` 仍需要概念编码器用于标签解释、词典和标题信号，不能仅把 512 维矩阵塞入当前 42 维索引。B/C/D 接入 OpenCLIP 时应使用独立核心，另行明确编码器类型与版本以及可选解释字段，不混合两个特征空间。

现有 Web 搜索可使用 `mode=single|two_stage`；`rerank` 若给出则优先于 `mode`；`pure=true` 关闭标题、标签、CLIP 附加分数和反馈。默认请求保留现有附加功能。Python 评估用 `use_cache=False`。`total_candidates` 现在是实际初筛候选数，`k` 仍是返回条数；阈值过滤可能使返回少于 K。模型缺失仍返回 503；模型就绪且库为空返回空结果。

```powershell
# 纯合成 30 视频 × 8 帧 × 512 维，不生成视频、不联网
python -m scripts.compare_retrieval --backend numpy

# 使用同一个编码器预计算的文件；NPZ 中为 video_ids/video_vecs/frame_vecs
python -m scripts.compare_retrieval --index snapshot.npz --query query.npy --k 5 --candidates 20
```

上面两种模式输出的时间仅用于流程检查，不能用一次调用代表 P50/P95 或真实检索质量。

## B 至 F 的接续任务

B：先与 A 确认是否恢复原预训练 OpenCLIP 方案。若恢复，实现本地权重路径、CPU/CUDA 设备、一次加载、推理模式、8 帧 RGB 预处理及标准 float32 缓存；缺少本地权重时明确提示，避免隐式下载。交付相同模型生成的文本/视频/帧特征以及模型版本。当前手工模型和 Chinese-CLIP 投影不能当作原方案已完成。

C：在安装依赖获准后联调 `/api/search` 新参数、错误信封及 OpenAPI，保持前端 JSON 兼容。将 OpenCLIP 编码器与独立检索核心装配；为非概念模型定义可选解释字段。当前服务模型未就绪时 503 是明确状态，不能伪装成成功检索。

D：保留现有 SQLite/任务队列/NPZ 机制。为 OpenCLIP 增加独立缓存命名或编码器标识，统一视频 ID、模型/预处理版本及 512 维 schema；视频、帧、时间和 ID 同批更新；验证重启、更新、删除和并发读写。如课程明确要求磁盘 `.faiss`，再与元数据版本一致地原子发布。当前 NPZ+JSON 是分两次替换，异常掉电可能产生校验不匹配并触发重建，不应宣称跨文件事务。

E：现有网页已具备搜索、播放、视频管理及系统页面。确认课程是否硬性要求 Vue 3，再决定迁移；对接候选数、纯向量对照。权重滑块已与服务配置同步，默认 0.4、支持 `[0,1]`。不要直接覆盖已有交互模块。

F：用固定特征、相同查询/标注及纯向量配置比较单阶段与两阶段；视频 ID 与正例标注一致。另测附加信号消融，区分视觉能力与标题/标签带来的提升。使用本次代码重新生成原始结果、Recall@1/5、重复计时 P50/P95、NumPy/真实 FAISS 对照；随机向量只用于逻辑和压力验证。现有脚本比较的是 NumPy 矩阵与 Python 循环，并未完成真实 FAISS 性能实验；同步/异步对照也需要实际运行验证。

## 后续单机或短租服务器部署准备

现有 Dockerfile/Compose、`VIDSCOPE_DATA_DIR`、API Key、CORS 和持久化目录已提供基础。现在无需租用或构建镜像。后续获准时先在确认过的 Python 版本中锁定依赖，增加可选 OpenCLIP/FAISS 依赖组及显式本地模型路径/设备配置。模型与数据不进 Git，提前准备并挂载；单个 FastAPI 进程加载一次模型，查询只编码文本并读取缓存向量。先采用一个应用进程与现有后台线程，避免多应用进程间内存索引和任务维护不一致。

迁移时复制完整数据目录（含数据库、模型、特征、索引及映射），或从原视频重新构建；不要只复制 `.faiss` 或单个 NPZ。保持路径相对数据根目录，使用环境变量指定新位置。展示前验证离线启动、就绪探针、上传/检索/播放、任务恢复与备份。CPU/GPU 与批量大小应由 B 的真实预计算耗时决定；无需独立大模型服务。

## 验证与未验证范围

本机已有 NumPy、pytest、OpenCV、Pillow、httpx、torch；缺少 FastAPI、python-multipart、OpenCLIP、FAISS，未为此安装依赖。

最终离线单元验证：68 项通过、1 项跳过（真实 FAISS 一致性测试）。运行 `tests/unit` 时，`test_security.py` 因缺少 FastAPI 无法收集，因此明确排除后运行其他单元测试；这不是全套测试通过。新增 HTTP 参数转发/校验测试只做了语法检查，尚未执行。原默认 pytest 临时目录存在访问限制，改用本聊天 `work/` 内的新临时目录后成功。

复现命令（从仓库根目录执行；`--basetemp` 必须是新的、专用测试目录，pytest 会管理该目录，不能指向已有资料）：

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -m pytest tests/unit --ignore=tests/unit/test_security.py --basetemp=全新专用测试目录 --tb=short
```

补充验证：82 个 Python 文件 AST 语法检查通过；Jinja 模板离线渲染及 alpha 配置值检查通过；`git diff --check` 通过。`python -m scripts.compare_retrieval --backend numpy` 用随机 30×8×512 特征完成两种策略，各返回 5 条结果。单元测试另外构造了精排确实改变首位的视频对，验证公式及排序；这些合成结果仅证明流程与数值逻辑。

未验证：真实 FAISS 本机执行、OpenCLIP 权重与编码、真实视频语义质量、HTTP/浏览器端到端、Docker 构建、服务器部署及性能实验。已增加 FAISS 条件测试，环境装好后应再次运行。当前修改不代表整个项目已经跑通或原方案所有模块已经完成。
