# 本地上传与真实视频处理

## 处理流程

正常服务运行在 `http://127.0.0.1:8000`。上传视频后返回任务编号，后台进行视频校验、OpenCV 均匀抽取 8 帧、OpenCLIP 编码、512 维特征缓存、SQLite 状态更新和 FAISS 索引更新。处理完成后可以用英文描述检索；准备本地 OPUS-MT 后也支持中文描述，见 [中英文检索](BILINGUAL_SEARCH.md)。页面支持多选视频、后台逐项处理和播放；不支持 ZIP 或软件安装包上传。

`http://127.0.0.1:3217` 是独立界面演示服务，上传和结果都是模拟的。验证真实处理请使用 8000 端口。

默认接受 MP4/MOV/MKV/WEBM/AVI/M4V，每个文件最大 200 MB、时长 0.8–180 秒。浏览器能否直接播放还取决于视频编码；演示建议使用 H.264 MP4。处理的是画面语义特征，不会自动生成文字摘要、字幕或精确动作标签。

## 在这台电脑启动

```powershell
cd C:\Users\xjh\Desktop\video-research
.\run.ps1 doctor
.\run.ps1 serve
```

Windows 启动脚本优先使用本项目 `.venv`。当前项目环境通过 `--system-site-packages` 只读复用本机已有 PyTorch 2.5.1+cu121 / torchvision 0.20.1+cu121，其余新增依赖安装在 `.venv`；没有卸载或替换全局科研依赖。关键版本记录在 `requirements-validated-win-cuda121.txt`，该文件针对当前 Windows/Python 3.12/CUDA 12.1 组合，不是通用 CPU 安装清单。

首次在其他机器准备时，需要创建独立环境并安装兼容依赖，再构建前端；不要把 `.venv` 目录复制到其他机器。Windows 旧 pip 读取含中文注释的 requirements.txt 时，使用 `python -X utf8 -m pip ...`。

## 模型与 GitHub

使用已预训练的 `laion/CLIP-ViT-B-32-laion2B-s34B-b79K`，不需要训练，也不需要独立模型 API 服务。只下载其中的 OpenCLIP 格式文件 `open_clip_model.safetensors`，不是同仓库另一种实现格式的 `model.safetensors`。

- 固定来源版本：`1a25a446712ba5ee05982a381eed697ef9b435cf`。
- 文件大小：605143316 字节。
- SHA256：`ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6`。
- 默认路径：`data/models/open_clip_model.safetensors`。
- 如放在其他位置，设置 `VIDSCOPE_OPENCLIP_WEIGHTS`；设备支持 auto/cpu/cuda。

显式准备或校验：

```powershell
# 只校验已有文件，不联网
.\.venv\Scripts\python.exe -X utf8 -m scripts.prepare_openclip
# 操作者明确选择后才下载，下载后验证大小与 SHA256
.\.venv\Scripts\python.exe -X utf8 -m scripts.prepare_openclip --download
```

准备脚本采用分段下载、有限重试和临时文件校验，完整文件验证通过才发布。正常启动、上传、检索及自动测试都不会调用下载脚本。运行时可以设置 `HF_HUB_OFFLINE=1`，显式要求 Hugging Face 组件离线。

GitHub 保存模型加载代码、依赖、固定来源、校验值与准备脚本。权重、视频、数据库、特征和 `.venv` 不提交 Git；当前 `.gitignore` 已忽略这些目录，并额外忽略 safetensors/pth/pt/onnx 模型文件。其他成员从同一来源显式准备权重即可，无需把 605 MB 模型再上传普通 Git 仓库。

官方来源：[模型文件](https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K/tree/1a25a446712ba5ee05982a381eed697ef9b435cf)、[GitHub 大文件说明](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github)。

## 验证方式

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\.venv\Scripts\python.exe -X utf8 -m pytest tests -ra
# 真实权重验收需主动指定已存在文件；测试本身不下载权重
$env:VIDSCOPE_TEST_OPENCLIP_WEIGHTS=(Resolve-Path data/models/open_clip_model.safetensors).Path
$env:VIDSCOPE_TEST_OPENCLIP_DEVICE='cuda'
.\.venv\Scripts\python.exe -X utf8 -m pytest tests/integration/test_openclip_real.py -ra
```

真实模型验收使用合成视频验证上传、任务完成、8×512 float32/L2 特征、缩略图/播放接口、两种检索、去重和索引冷加载；这项验收不代表真实场景检索准确率。正式效果仍需合法真实视频和人工标注评估。

2026-12-11 本机验收结果：139 项常规测试通过，1 项主动指定权重的真实 CUDA 模型验收通过，4 项前端测试和生产构建通过。常规测试中默认跳过真实模型验收，避免测试隐式下载；已另外显式运行该项并通过。FastAPI/Starlette 对当前 httpx 测试客户端有一项弃用提示，不影响上述测试结果。

实际 8000 端口网页也已通过文件选择器上传一个标记为“本地处理验证 合成片段”的 H.264 测试视频，后台任务 DONE、视频 READY，健康检查就绪；特征缓存、FAISS 冷加载和英文查询返回一致 ID。播放器 duration=2、readyState=4、无媒体错误。页面上传成功后自动切到视频库，便于查看后台状态。单个合成片段的通过不代表真实数据集质量验收。
