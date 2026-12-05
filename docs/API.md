# API 速查

完整交互式文档：`/api/docs`，OpenAPI：`/api/openapi.json`。
所有错误统一为：

```json
{"error": {"code": "validation_error", "message": "…", "hint": "…", "details": {}}}
```

## 检索

`GET /api/search?q=海边日落&k=8&mode=two_stage&alpha=0.55&candidate_k=20`

成员 A 检索参数补充：

- `mode=single|two_stage` 保持原用法；可选 `rerank=false|true` 覆盖 `mode`。
- `candidate_k` 为正整数（HTTP 上限 100000），默认读取 `VIDSCOPE_CANDIDATES=20`。
  实际候选数为 `min(已就绪且在索引中的视频数, max(k, candidate_k))`，先排除失效视频，再取候选。
- `alpha` 范围 `[0,1]`，默认 0.55；0 表示只用帧级分数，1 表示只用粗排分数。
- `pure=true` 关闭标题、人工标签、CLIP 附加信号与用户反馈，供 F 公平比较两种算法；默认 false 保留已有信号。
- `total_candidates` 现在表示实际进入精排的候选并集大小（视觉 ∪ 标题 ∪ CLIP ∪ 标签，最多约 4×candidate_k）；`k` 仍为返回结果数。空库在模型已就绪时返回空列表；模型缺失仍返回 503。
- 结果候选集是 `视觉 Top-N ∪ 标题 Top-N ∪ CLIP Top-N ∪ 标签 Top-N`；标题只在视觉分数较低时生效（置信门），避免高置信视觉被标题带偏。
- `results[].score` 是**按本次结果最高分归一的相对分**（0–1，最高为 1）；原始未截断融合分见 `signals` 中 `final`。
- Python 评估可传 `use_cache=False`，同时关闭缓存读取与写入。HTTP 未新增缓存开关。

独立向量接口、特征契约和 B—F 衔接事项见 `docs/LEADER_A_HANDOFF.md`。

```bash
curl -s "http://127.0.0.1:8000/api/search?q=a%20person%20playing%20badminton&k=5" | jq
```

响应要点：

- `query_concepts`：查询理解结果（概念 + 权重），可解释"为什么这样排"；
- `results[].matched_concepts`：该视频与查询共同命中的概念；
- `results[].best_time_s`：帧级精排找到的最佳匹配时刻；
- `results[].text_score`：标题信号与查询的概念相似度（0 表示无标题或未命中）；
- `results[].manual_tags`：人工标签（若已设置）；
- `results[].signals`：分数来源（粗排/精排/标题/人工标签/CLIP/最终）；
- `results[].reasons`：人类可读的解释，例如"概念匹配：羽毛球 0.21""标题匹配 0.90"；
- `took_ms`、`cached`、`index_version`：性能与一致性线索。

## 视频

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/videos` | multipart 上传，返回 `video_id` + `job_id`（202） |
| GET | `/api/videos` | 分页列表；`page`、`page_size`、`status`、`q` |
| GET | `/api/videos/{id}` | 详情 |
| GET | `/api/videos/{id}/stream` | 视频流（支持 Range） |
| GET | `/api/videos/{id}/thumb/{i}` | 缩略图 |
| GET | `/api/videos/{id}/similar?k=6` | 相似视频（含共同概念解释） |
| POST | `/api/videos/{id}/enrich` | 触发 OCR/ASR 文本提取（202 + job） |
| GET | `/api/videos/{id}/text` | OCR/ASR 段落与时间戳（未提取返回 404） |
| POST | `/api/videos/{id}/retry` | 重试失败的处理任务 |
| PUT | `/api/videos/{id}/tags` | 设置人工标签（即时影响检索排序，空数组表示清除） |
| DELETE | `/api/videos/{id}` | 删除视频与派生数据（含文本 JSON） |
| GET | `/api/videos/export` | 导出元数据 JSON |

```bash
curl -s -F "file=@demo.mp4;type=video/mp4" http://127.0.0.1:8000/api/videos
curl -s http://127.0.0.1:8000/api/jobs/job_xxx

# 人工纠错：把自动标签改成 badminton，下一次检索立即生效
curl -X PUT -H "Content-Type: application/json" \
     -d '{"concepts":["badminton","sport"]}' \
     http://127.0.0.1:8000/api/videos/vid_xxx/tags
```

## 任务

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/jobs?limit=20&status=RUNNING` | 任务列表 |
| GET | `/api/jobs/{id}` | 详情（progress/attempts/error） |
| POST | `/api/jobs/{id}/cancel` | 取消 |

## 反馈

`POST /api/feedback`

```json
{"query": "海边日落", "video_id": "vid_xxx", "label": "relevant", "rank": 1}
```

同一查询的下一次检索会应用 Rocchio 调整。

## 系统

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/system/health` | 综合健康检查 |
| GET | `/api/system/stats` | 视频/索引/任务/指标/能耗 |
| GET | `/api/system/concepts` | 概念词典 |
| GET | `/api/system/examples` | 示例查询 |
| GET | `/api/system/audit` | 审计日志 |
| POST | `/api/system/maintenance/reindex` | 重建索引（需写权限） |
| POST | `/api/system/maintenance/backup` | 备份数据库 |

探针：`/health/live`、`/health/ready`；指标：`/metrics`（Prometheus 文本格式）。

## 写操作鉴权

设置 `VIDSCOPE_API_KEY` 后，所有 POST/DELETE 需带：

```bash
curl -X POST -H "X-API-Key: $VIDSCOPE_API_KEY" ...
```