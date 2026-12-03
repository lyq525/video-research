# 部署与运维手册

## 1. 环境要求

| 项 | 最低 | 说明 |
|---|---|---|
| Python | 3.10+ | 3.11 镜像已在 Dockerfile 中验证 |
| 内存 | 1 GB | 80–200 段视频规模 |
| 磁盘 | 1 GB + 视频体积 | 特征与索引约每段 30KB |
| GPU | 不需要 | 全部 CPU 推理 |
| 外网 | 运行时不需要 | 仅首次抓取语料需要 |

## 2. 快速开始

```bash
# 首次：安装依赖、抓取演示语料、导入、训练、建索引
./run.sh setup

# 日常启动
./run.sh
# 打开 http://127.0.0.1:8000
```

分步执行：

```bash
pip install -r requirements.txt
python scripts/fetch_corpus.py --per-concept 6 --resolution 360
VIDSCOPE_FRAMES=16 python scripts/import_corpus.py
python scripts/train_model.py --cv
python scripts/reindex.py
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

已有数据时，直接启动即可；若模型或索引缺失，系统会在健康检查中提示，
检索接口返回 503 并给出修复命令。

## 3. 配置

所有配置项均可通过环境变量覆盖，见 `.env.example`。常用项：

| 变量 | 默认 | 作用 |
|---|---|---|
| `VIDSCOPE_DATA_DIR` | `./data` | 数据根目录（视频/特征/索引/数据库） |
| `VIDSCOPE_FRAMES` | `8` | 每视频抽帧数（能耗/质量权衡） |
| `VIDSCOPE_CANDIDATES` | `20` | 两阶段精排候选数 |
| `VIDSCOPE_ALPHA` | `0.55` | 粗排权重 |
| `VIDSCOPE_WORKERS` | `2` | 后台工作线程数 |
| `VIDSCOPE_MAX_UPLOAD_MB` | `200` | 上传上限 |
| `VIDSCOPE_API_KEY` | 空 | 写操作 API Key，空表示不鉴权 |
| `VIDSCOPE_RATE_SEARCH` | `120` | 每 IP 每分钟检索次数 |
| `VIDSCOPE_RATE_UPLOAD` | `10` | 每 IP 每分钟上传次数 |
| `VIDSCOPE_CORS_ORIGINS` | 空 | 跨域白名单，逗号分隔 |
| `VIDSCOPE_WEBHOOK_URL` | 空 | 视频就绪事件回调 |

## 3.1 可选能力：OCR / ASR / CLIP

基础系统不依赖这些组件；缺失时健康检查显示 `available: false`，检索自动跳过对应信号。

```bash
pip install -r requirements-optional.txt
python scripts/fetch_optional_models.py --all
python scripts/build_clip_index.py --frames 4
python scripts/train_clip_projection.py
```

| 组件 | 体积 | 用途 | 关闭方式 |
|---|---|---|---|
| Chinese-CLIP 图像塔 | 330 MB | 离线建 CLIP 索引 | `VIDSCOPE_CLIP_WEIGHT=0` |
| CLIP 投影 | 85 KB | 512→42 维概念投影 | 同上 |
| Vosk 中文小模型 | 66 MB | 离线 ASR | `VIDSCOPE_ASR=0` |
| RapidOCR | 约 15 MB | 关键帧 OCR | `VIDSCOPE_OCR=0` |

**资源**：CLIP 建索引约 126s/157 段（4 帧/段）；单段 OCR 约 4–8s；ASR 约 0.1× 实时（CPU 小模型）。

**目录**：

- `data/models/`：模型文件（不提交 git）；
- `data/clip/index.npz` + `projection.npz`：CLIP 信号；
- `data/text/{video_id}.json`：OCR/ASR 文本；删除视频时同步删除。

**合规**：模型权重遵循上游许可证（Chinese-CLIP、Vosk、RapidOCR），本仓库不分发权重；
B 站等外部视频仅限本地测试，不随仓库分发。

## 4. 容器部署

```bash
docker compose up --build -d
curl -fsS http://127.0.0.1:8000/health/live
```

数据卷为 `./data`，容器重建不丢数据。模型与语料需在宿主机准备一次：

```bash
python scripts/fetch_corpus.py --per-concept 6 --resolution 360
VIDSCOPE_FRAMES=16 python scripts/import_corpus.py
python scripts/train_model.py --cv
```

## 5. 数据布局与备份

```
data/
├── app.db                 # SQLite（元数据/任务/反馈/审计）
├── videos/                # 原始视频
├── thumbs/                # 缩略图
├── features/              # 每视频帧特征 .npz
├── index/                 # index.npz + index.json（校验和/版本）
├── backups/               # 索引/数据库备份
├── quarantine/            # 隔离的问题文件
├── model/local_encoder.npz# 本地语义模型
└── corpus/                # 演示语料与 manifest（可删除）
```

- 备份：`curl -X POST -H "X-API-Key: $KEY" http://localhost:8000/api/system/maintenance/backup`
  或直接复制 `data/app.db` 与 `data/index/`。
- 恢复：停止服务 → 还原 `app.db`、`index/`、`model/`、`features/` → 启动。
- 重建索引：`python scripts/reindex.py` 或系统页"重建索引"。

## 6. 升级与迁移

1. 拉取新代码，`pip install -r requirements.txt`。
2. 若概念词典或模型格式变化：`python scripts/train_model.py` → `python scripts/reindex.py`。
3. 数据库 schema 变更通过 `SCHEMA_VERSION` 与 `_SCHEMA` 的 `CREATE TABLE IF NOT EXISTS` 兼容；
   破坏性变更需提供迁移脚本（当前版本无破坏性变更）。

## 7. 故障排查

| 现象 | 检查 | 处理 |
|---|---|---|
| 首页返回 503 / "模型尚未就绪" | `/api/system/health` 的 `model` 项 | 运行 `scripts/train_model.py`，再 `reindex` |
| 检索结果为空 | 索引是否有视频、查询是否命中概念 | 查看 `notes`；换更具体的描述；确认语料已导入 |
| 上传 422 | 文件头、扩展名、时长 | 见错误 `hint`；问题文件在 `data/quarantine/` |
| 任务一直 QUEUED | worker 是否启动、队列深度 | 查看 `/api/jobs`；重启服务触发 stale 恢复 |
| 429 | 触发限流 | 等待 `Retry-After` 或调整 `VIDSCOPE_RATE_*` |
| 磁盘满 | `/api/system/stats` 的 `disk` | 清理 `quarantine/`、旧备份、未使用视频 |

## 8. 性能与能耗调优

| 目标 | 调整 |
|---|---|
| 降低延迟 | 降低 `VIDSCOPE_CANDIDATES`（如 10）；增大缓存 |
| 提高召回 | 提高候选数（如 40）；提高 `VIDSCOPE_FRAMES` |
| 降低能耗 | 降低抽帧数（4）与候选数（5）；启用查询缓存 |
| 提高吞吐 | 增加 `VIDSCOPE_WORKERS`（CPU 核数以内） |

## 9. 安全加固（生产）

1. 设置 `VIDSCOPE_API_KEY`，所有写操作带 `X-API-Key`。
2. 置于 Nginx/Caddy 之后，启用 TLS 与访问日志；限制请求体大小。
3. 仅对内网开放；不要将 `/api/docs` 暴露到公网（可在反向代理层屏蔽）。
4. 定期备份 `data/app.db` 与 `data/index/`，并验证恢复流程。
5. 监控 `/metrics` 的 `http_requests_total`、`search_latency_seconds` 与队列深度。