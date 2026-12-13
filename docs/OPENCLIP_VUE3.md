# OpenCLIP 与 Vue3 迁移交接

> 中英文查询：新增本地 OPUS-MT 中译英，英文直接进入 OpenCLIP；共用既有视频索引。模型准备、API 新字段和验证方式见 [中英文检索](BILINGUAL_SEARCH.md)。

> 2026-12-11：本机已准备项目依赖与校验通过的预训练权重，并通过真实 GPU 编码、上传任务、检索与持久化验收；最新启动说明见 [本地视频处理](LOCAL_VIDEO_PROCESSING.md)。下面保留迁移阶段的实现说明与原验收记录。

2026 年 12 月 7 日，基于 e8965da。本次确定采用原课程方案的 OpenCLIP，不训练新的概念分类模型。默认后端为 OpenCLIP，旧模型仅通过 `VIDSCOPE_ENCODER=local` 显式选择；不会在缺模型时自动回退。

## A 已完成的代码

独立检索核心继续使用归一化 float32 视频向量粗排、Top20 候选（至少覆盖 K）、max 帧相似度精排，默认 0.4/0.6 融合。单阶段/两阶段、候选数和权重均可通过 API 与 Vue 页面配置。OpenCLIP 返回真实融合分数，不将第一名强制显示为 100%。同分按稳定视频 ID 排序，过滤失效 ID，拒绝模型版本或映射不一致。

新增 `backend/encoder/openclip.py`，作为接 B 编码结果与现有入库流水线的适配器：从明确的本地文件加载 ViT-B-32，使用配套预处理和 tokenizer，图文特征均为 512 维、L2 归一化。图像只在入库时编码，文本在查询时编码；provider 在进程内复用模型，推理使用 eval/inference_mode。提供最小 OpenCV 图像编码连接，默认均匀采样 8 帧，短视频重复有效帧。这个连接已用模拟编码器验证，不代表真实权重推理通过。

OpenCLIP 不再把潜在维度当作 42 个有名称的概念。标题、人工标签、Chinese-CLIP 投影、反馈重排不混入课程纯向量基线；反馈可以保存给 F，但不会自动改变当前排序。旧版文字增强/标签编辑功能仅在 local 模式使用。API 路由与响应字段保持兼容，概念解释列表在 OpenCLIP 下为空。

缓存分开存储：

- `data/features/openclip/{video_id}.npz`：`video` (512)、`frames` (8,512)、`times`、`encoder_version`、meta。
- `data/index/openclip/index.npz` 和 `index.json`：向量、ID、版本及校验和。FAISS 已安装时导出 `faiss/snapshot-*/index.faiss` 与 `video_ids.json`，由 `faiss/faiss.json` 最后发布版本指针；加载失败可从 NPZ 重建。完整机制及离线实验见 [12 月 8 日交接](OFFLINE_CODE_HANDOFF.md)。
- 编码器版本包含权重 SHA256。更换权重后，旧特征会被拒绝，必须重新抽取并重建；不能把旧 42 维文件移到新目录假装转换。

## Vue3 前端

入口为 `frontend/src/main.js`，根组件 `App.vue`，三个页面在 `src/views/`，共享视频卡片、上传和播放组件在 `src/components/`。采用 Vue 3 SFC + Vite，完整构建到 `frontend/dist/`；没有 CDN、运行时编译器或页面内 eval。原 Jinja 模板/原生脚本保留作历史参考，不再被 UI 路由使用。

搜索页支持英文描述、Top-K、候选数、模式/权重、空结果、加载与错误状态、播放和相关性反馈。视频库支持分页筛选、上传、任务轮询/取消、失败重试、删除确认和播放；旧版概念标签/OCR 操作按编码器类型显示。系统页显示模型就绪原因、编码维度、采样帧数、索引状态、重建与审计，支持当前浏览器会话内的写操作 API Key。

生产模式仍为同源单服务：FastAPI `/`、`/library`、`/system` 返回 Vue 构建入口，`/ui/*` 返回打包资源，API 保持 `/api/*`。构建缺失时返回 503 和明确说明。Docker 已补 Node 构建阶段，但未构建镜像。开发模式使用 Vite proxy 转发 API、health 和原静态素材。

本机经用户同意仅用 npm 已有缓存离线安装了前端依赖，生成 package-lock.json。因最新 postcss 包未缓存，固定使用已有的 8.5.15；未联网安装。Node 版本为 24。以后在网络环境准备依赖可运行：

```powershell
cd frontend
npm ci --ignore-scripts
npm test
npm run build
```

`frontend/dist/` 和 node_modules 不提交 Git；从源码部署须先构建，或使用多阶段 Dockerfile。运行中的后端若先于 dist 创建启动，需要重启后端以挂载 `/ui`。Vite 开发入口是其输出的根地址，生产资源使用 `/ui/` 前缀。环境变量不会自动从 `.env.example` 读取，启动前应在 shell/部署系统中显式设置。

## 仍需准备和验证的事项

Python 环境、模型权重和视频没有安装/下载。本机已有 PyTorch 2.5.1+cu121，但缺少 FastAPI、python-multipart、OpenCLIP、FAISS。请使用本项目独立环境，不直接修改 A3PRVR 科研环境。`requirements-openclip.txt` 排除了需要 PyTorch >=2.6 的 OpenCLIP 4.x；3.x 的具体依赖组合仍需在独立环境安装和真实测试后锁定。不要将安装依赖等同于权重已准备。

准备时需要 B/C 协调匹配的 torch、torchvision、OpenCLIP、CUDA/CPU 组合，再安装后端 requirements.txt 与 requirements-openclip.txt。本次未执行这些安装。只需预训练推理，不需要训练 OpenCLIP，不需要下载 LAION 数据集或部署独立模型服务。

权重必须来自原方案 `laion/CLIP-ViT-B-32-laion2B-s34B-b79K`，使用与 OpenCLIP 格式匹配的文件，如 `open_clip_model.safetensors`；不同实现格式的 model.safetensors 不能仅凭扩展名互换。代码不会自动验证“权重一定来自 LAION 原方案”，因此应记录下载来源和校验值。示例设置仅供操作者之后执行：

```powershell
$env:VIDSCOPE_ENCODER='openclip'
$env:VIDSCOPE_OPENCLIP_WEIGHTS='D:\已准备的模型\open_clip_model.safetensors'
$env:VIDSCOPE_DEVICE='auto'
$env:VIDSCOPE_FRAMES='8'
$env:VIDSCOPE_ALPHA='0.4'
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

新视频可从页面上传。已有视频切换编码器或权重时，准备好环境和权重后再运行 `python scripts/reextract.py --frames 8`，为 READY 视频重新提取并建索引；FAILED 视频走重试。操作前备份 data。重新抽取未必能恢复缺失的源文件，应先确认原视频存在。

`run.sh` 默认启动和 demo 不再隐式安装或下载；setup 只导入已存在 manifest，OpenCLIP 模式先检查本地模型，local 模式才训练旧概念模型。Mixkit 获取脚本仍需操作者明确调用，未在本次运行。

A/B：验证真实权重、RGB 预处理、8 帧抽取、CPU/CUDA 和真实 FAISS；C/E：补全真实 HTTP 与页面联调；D：继续验证完整数据备份、崩溃/并发与删除；F：提供至少 20 段视频及人工标注，扩展到约 100 段与 50 条查询，运行新评估工具并补实际 HTTP 与峰值内存实验。磁盘 FAISS 导出、模拟前端及离线实验代码已于 12 月 8 日补齐。新的 OpenCLIP 版本必须重测，旧概念模型的图表不能沿用。

## 12 月 7 日验证记录（最新结果见 12 月 8 日交接）

离线 Python 单元测试为 **79 项通过、1 项跳过**（真实 FAISS）；依赖 FastAPI 的 `tests/unit/test_security.py` 未执行。84 个 Python 文件 AST 语法检查及 `git diff --check` 通过。测试包含模拟 OpenCLIP 的本地加载参数、RGB 转换、归一化/池化、512 维无概念检索、短视频处理、缓存版本拒绝、权重切换后就绪检查，以及合成视频入库、索引重建、重启加载和检索。模拟对象不衡量语义准确率。

Vue 生产构建与 3 项接口工具测试通过。浏览器通过独立本地模拟服务检查了模式切换、结果、空结果、503 错误、视频库、删除确认、系统页、维护反馈、合成文件上传和 H.264 视频加载（duration=2、readyState=4、无媒体错误）；检查了窄屏布局和桌面无横向溢出。这是前端交互验证，不是 FastAPI 与真实模型的端到端验证。测试服务不属于产品，不会在正常启动时使用。

真实 OpenCLIP、真实 FAISS、完整 FastAPI HTTP、安全测试、Docker、真实视频质量和 GPU 性能仍未验证。本次未提交或推送新修改。
