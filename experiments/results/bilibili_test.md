# B 站视频接入实验

## 1. 目的

验证系统能否把公开的 B 站视频接入现有检索库，并观察**跨域**（Mixkit 素材 → B 站用户内容）
对自动标注与检索排序的影响。

## 2. 方法

1. 用 `scripts/fetch_bilibili.py` 通过 B 站公开搜索 API 找视频，`yt-dlp` 下载 360p/480p 的
   **H.264 视频轨**（无需音频；AV1/HEVC 在 OpenCV 下解码不稳定）。
2. 通过 `POST /api/videos` 正常上传，系统走与普通视频完全相同的入库流程。
3. 先测"零标注"表现：让模型自动打标、并测其在对应查询中的排名。
4. 再测"少量标注 + 重训"：把这 7 段视频的真实概念写入数据库，重新训练 + 重建索引。

## 3. 样本

| 概念 | BVID | 标题（截断） | 时长 | 分辨率 |
|---|---|---|---|---|
| badminton | BV196421G7qV | 学习一下高手的高远球对拉 | 56.1s | 360×640 |
| badminton | BV1rpW368EFm | 国家健将被桃田打笑了 | 47.0s | 360×640 |
| basketball | BV1SWyhzPEWo | 篮球比赛现场 | 29.1s | 360×640 |
| basketball | BV1zknd6CEQ8 | 邯郸篮球回放 | 17.6s | 360×640 |
| beach | BV1sR4y1t7Rg | 海浪 浪花 海边 水 | 38.3s | 1280×720 |
| coffee | BV1o4yzzAEWs | 家用咖啡机打奶泡教程 | 46.4s | 360×640 |
| yoga | BV1X1W46fEiX | 瑜伽打卡，一字马练习 | 74.3s | 360×640 |

> 均为竖屏或近景、带字幕/贴纸的用户内容，与 Mixkit 的横屏空镜差异明显。

## 4. 结果

### 4.1 自动标注（Top-1 概念）

| 片段 | 零标注预测 | 标注重训后 |
|---|---|---|
| badminton #1 | running ❌ | badminton ✅ |
| badminton #2 | car_highway ❌ | badminton ✅ |
| basketball #1 | sunset ❌ | basketball ✅ |
| basketball #2 | flowers ❌ | basketball ✅ |
| beach | fireworks ❌（beach 第 2） | fireworks ❌（beach 第 2） |
| coffee | cooking ❌（coffee 第 6） | coffee ✅ |
| yoga | cooking ❌ | yoga ✅ |

正确率：**0/7 → 6/7**。

### 4.2 对应查询中的排名（库内 164 段时）

| 概念 | 查询 | 零标注 | 标注重训 |
|---|---|---|---|
| badminton | 打羽毛球 | 9 | **3** |
| badminton | 打羽毛球 | 10 | **2** |
| basketball | 篮球比赛 | >48 | **8** |
| basketball | 篮球比赛 | >48 | **6** |
| beach | 海边海浪 | >48 | **8** |
| coffee | 咖啡拉花 | 18 | **5** |
| yoga | 瑜伽练习 | >48 | **6** |

- 零标注：只有 2/7 片段进入对应查询前 10（badminton 9/10），咖啡第 18，其余未进前 48。
- 标注 + 重训：**7/7 片段进入前 10（2–8 名）**。

### 4.3 代价

- 留一交叉验证 Top-1：0.3248 → 0.2988（新增跨域样本更难，且只增加了 7 段）。
- 主评测仍以 157 段 Mixkit 语料为准；本实验只用于观察跨域行为。

## 5. 结论

1. **能接入**：B 站视频可以作为普通视频上传、抽帧、入库、被检索；技术链路无障碍。
2. **零标注效果差**：跨域（竖屏、字幕、室内光、特写）导致视觉特征分布偏移，
   线性概念模型几乎无法正确打标，排序也随之失效。
3. **少量标注即可显著改善**：7 段标注 + 一次重训，就把 7/7 片段拉进前 10。
   这说明系统的"概念空间"是**可教**的，适合课程演示中的增量适配。
4. **要真正规模可用**，应换用更强的视觉编码器（`EncoderPort` 已预留）或在目标域做持续标注。

## 6. 复现

```bash
pip install yt-dlp
python scripts/fetch_bilibili.py --keyword "羽毛球" --limit 3 --tags badminton
python scripts/fetch_bilibili.py --bvid BV1sR4y1t7Rg --tags beach
python scripts/import_corpus.py --manifest data/external/bilibili/manifest.json
python scripts/train_model.py --cv
python scripts/reindex.py
```

删除外部测试视频：在"视频库"页删除，或调用 `DELETE /api/videos/{id}`，然后重训/重建索引。

## 7. 长度是不是主因？

另做了一组 15 秒截短对照（4 段视频、同一 157 段模型）：标签 4/4 仍然错误，排名变化在噪声范围。
说明瓶颈是**视觉域偏移 + 缺少文本/语音信号**，不是采样密度。详见
[bilibili_short_test.md](bilibili_short_test.md)。

## 8. 合规提示

- B 站视频版权归原作者所有，**仅用于本地课程测试**，不要随代码仓库/报告分发。
- 不绕过登录、付费、DRM 或地区限制；只下载公开可访问的视频流。
- 优先使用自己上传、已授权或平台公开素材；正式展示时建议替换为自有视频。
- 产物位于 `data/external/`，已在 `.gitignore` 中忽略。