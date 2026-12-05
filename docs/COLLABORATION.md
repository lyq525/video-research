# 协作与 GitHub 使用指南

> 目标：把 **video-search** 这个程序本身放进 Git 仓库；数据、模型、数据库、密钥不提交。
> 队友 clone 后，用一条 setup 命令生成演示数据，就能打开浏览器看到效果。

---

## 1. 仓库里放什么、不放什么

| 放进去 | 不放进去（已在 .gitignore） |
|---|---|
| backend/、frontend/、tests/、scripts/、docs/、experiments/ | data/videos、data/corpus |
| README、requirements、run.sh、Dockerfile、Makefile | data/features、data/thumbs、data/index |
| deliverables/ 下的 PPT | data/model、data/models、data/clip、data/text |
| tools/quality-tactics-template/ | data/app.db、data/backups、data/quarantine |
| .github/workflows/ci.yml | .env、.venv、__pycache__、日志 |

粗略体积：代码 + 文档 + PPT + 模板约 2 MB；data 目录约 1.1 GB，**绝对不能提交**。

---

## 2. 维护者：第一次上传

在 video-search 目录执行：

    cd video-search
    git init -b main
    git add -A
    git commit -m "feat: initial VidScope"

先检查没有大文件：

    git status --short
    git ls-files -z | xargs -0 du -ch | tail -1

正常应该在几 MB 以内。然后创建 GitHub 私有仓库并推送（已登录 gh 时）：

    gh repo create vidscope --private --source=. --remote=origin --push

也可以先在 GitHub 网页新建空仓库，再：

    git remote add origin https://github.com/<你的账号>/vidscope.git
    git push -u origin main

最后在仓库 Settings → Collaborators 里把队友加进来。

**建议私有**：实验记录里包含 B 站 BV 号、标题和课程材料；公开前要自行检查版权与隐私。

---

## 3. 队友：pull 之后最短路径

需要：Python 3.10+、Git。Windows 建议用 Git Bash 或 WSL 执行 ./run.sh；
不想用 bash 也可以按 run.sh 里的四条命令手动执行。

### 3.1 基础版（推荐，先看到效果）

    git clone https://github.com/<你的账号>/vidscope.git
    cd vidscope
    python3 -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    python -m pip install -r requirements.txt
    ./run.sh setup
    ./run.sh

浏览器打开 http://127.0.0.1:8000 。

setup 会做四件事：

1. 从 Mixkit 下载 157 段免费演示视频（约 175 MB）；
2. 导入并计算特征；
3. 训练本地双编码器；
4. 重建索引。

首次约 5–15 分钟，取决于网络和 CPU。之后直接 ./run.sh 启动。

### 3.2 想更快（网络慢 / 只想看界面）

    VIDSCOPE_PER_CONCEPT=2 ./run.sh setup

每个概念只抓 2 段（约 56 段），数据量小，训练和索引更快；效果会比 157 段弱，但界面、检索、标签、解释、相似视频都能看。

### 3.3 验证是否成功

    make test
    curl http://127.0.0.1:8000/health/ready

应该看到 79 项测试通过、health 返回 ok 且 index.videos 大于 0。

---

## 4. 想看到 OCR / ASR / CLIP 的完整效果

基础版不包含可选大模型，避免队友被迫下载数百 MB。需要时：

    python -m pip install -r requirements-optional.txt
    python scripts/fetch_optional_models.py --all
    python scripts/build_clip_index.py --frames 4
    python scripts/train_clip_projection.py
    ./run.sh

- Chinese-CLIP 图像塔约 330 MB，建索引约 2 分钟；
- Vosk 中文模型约 66 MB；
- RapidOCR 约 15 MB；
- 重启后视频库卡片出现“文本”按钮，播放器显示相似视频与分数来源；
- 不装也能跑，健康检查里 text/clip 会显示 available=false。

更细的部署说明见 docs/DEPLOYMENT.md。

---

## 5. 为什么不把 data 放进 Git

data 里有：

- 157 段 Mixkit 视频（约 175 MB）和下载缓存（约 184 MB）；
- 6 MB 特征、5 MB 缩略图、索引与数据库；
- 可选模型 828 MB（CLIP/Vosk/RapidOCR）；
- SQLite 审计日志与上传记录。

GitHub 单文件 100 MB 限制且仓库会迅速膨胀；数据和环境应由每台机器本地生成。

如果网络实在不可用，可以让维护者通过**网盘 / GitHub Release**分享一份 data 压缩包（不要用 Git 提交）：

    tar -czf vidscope-demo-data.tar.gz data/corpus data/videos data/features data/thumbs data/model data/index data/app.db

队友解压到项目根目录的 data/ 下即可。注意：Mixkit 素材的再分发条款、以及 data/app.db 里的本机记录，公开前要确认。

---

## 6. 日常协作流程

    git checkout -b feat/your-change
    # 改代码 / 写测试
    make test
    git add ...
    git commit -m "..."
    git push -u origin feat/your-change

然后在 GitHub 发 Pull Request。main 分支建议开启保护：合并前必须通过 CI。

CI 在 .github/workflows/ci.yml，只安装基础依赖并跑 52 项测试；不下载任何数据/模型，
所以不会因为外网或大文件卡住。

---

## 7. 常见问题

| 现象 | 处理 |
|---|---|
| /health/ready 返回 503，index_missing | 先跑 ./run.sh setup |
| 模型缺失 / 检索 503 | 确认 data/model/local_encoder.npz 存在；重跑 setup |
| 端口被占用 | VIDSCOPE_PORT=8001 ./run.sh |
| pytest 报第三方插件错误 | 用 make test（内部禁用插件自动加载） |
| 中文路径/编码异常 | 使用 Python 3.10+，在项目根目录启动 |
| 视频库“文本”按钮无效 | 确认 requirements-optional 已装、模型已下载；看 /health/ready 的 text |
| CLIP 没有效果 | 确认 data/clip/index.npz 与 projection.npz 存在；看 VIDSCOPE_CLIP_WEIGHT |
| 想重置演示数据 | 删除 data/ 下生成目录，重新 ./run.sh setup |
| Windows 没有 bash/make | 用 Git Bash/WSL；或按 run.sh 与 Makefile 中的命令手动执行 |
| push 被拒绝，提示 workflow scope | 执行 gh auth refresh -s workflow 后重试，或在 GitHub 网页上传 .github/workflows/ci.yml |

---

## 8. 安全与合规

- .env 已在 .gitignore，不要把 API Key、Cookie、Token 写进代码；
- data/app.db 有审计与上传记录，不提交；
- B 站/抖音视频只做本地测试，不随仓库分发；
- Mixkit 素材遵循其许可；公开仓库前确认再分发条款；
- 课程材料与答辩 PPT 建议放在私有仓库；
- 当前仓库没有附加 LICENSE，默认保留权利；如果要公开或允许复用，请先补 MIT/CC 等许可证并确认第三方素材条款。