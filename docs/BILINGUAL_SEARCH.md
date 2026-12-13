# 中英文视频检索

2026-12-11：保留已有 LAION OpenCLIP ViT-B/32 和全部视频特征。中文先通过本地 OPUS-MT 转为英文，再交给同一个 OpenCLIP 文本编码器。英文直接编码。两种查询最终都走原来的单阶段或两阶段检索，不需要重新抽帧、训练或重建索引，也不使用付费 API。

这属于“本地翻译辅助的中英文检索”，不是将 OpenCLIP 本身训练成中文模型。翻译有可能遗漏动作、数量或专有名词；页面会显示实际检索描述，必要时可改成更明确的中文或直接输入英文。界面仍以中文显示。

针对实测中短语被译成歌词样式、以及“投篮”被译为“在篮子里”的问题，中文输入会补句末标点，并在翻译前应用小型篮球术语表（篮球投篮/投篮、扣篮）。术语表只修正文本表达，不关联具体视频或修改检索分数；其余中文仍由真实翻译模型处理。

## 模型与文件

- 原模型：[Helsinki-NLP/opus-mt-zh-en](https://huggingface.co/Helsinki-NLP/opus-mt-zh-en)，赫尔辛基大学 OPUS-MT 项目，原模型许可证 CC BY 4.0。
- 本机采用 [gaudi 的 CTranslate2 转换版本](https://huggingface.co/gaudi/opus-mt-zh-en-ctranslate2/tree/05d8fc158397bae0c65b8d46c858b6c18e094c12)，固定提交 `05d8fc158397bae0c65b8d46c858b6c18e094c12`。转换仓库标注 Apache-2.0；保留原模型来源和 CC BY 4.0 署名信息，不以转换仓库标签替代上游许可。
- 仅保存五个运行文件，合计 **158418035 字节（约 158 MB / 151 MiB）**，不下载 PyTorch 原权重或 Transformers。
- 默认路径：`data/models/opus-mt-zh-en-ct2/`，文件为 `model.bin`、`config.json`、`shared_vocabulary.json`、`source.spm`、`target.spm`；`source.json` 保存来源、固定版本与校验值。
- 翻译采用 CPU int8、最多 4 个运算线程；OpenCLIP 仍按原配置使用 CUDA 或 CPU。新增翻译不额外占用 GPU 显存。
- 依赖：`requirements-translation.txt` 中的 CTranslate2 4.8.0、SentencePiece 0.2.1。本机原环境已具备这两个库，因此本次无需安装新依赖。

官方推理说明：[CTranslate2 OPUS-MT](https://opennmt.net/CTranslate2/guides/opus_mt.html)、[Transformers 转换模型的特殊符号规则](https://opennmt.net/CTranslate2/guides/transformers.html#special-tokens-in-translation)。本转换版需要为源分词显式添加 `</s>`。

## 换电脑时准备

在项目独立环境中安装翻译依赖；以下安装和下载命令都需操作者主动执行，服务启动不会执行它们：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pip install -r requirements-translation.txt
.\.venv\Scripts\python.exe -X utf8 -m scripts.prepare_translation --download
# 仅校验已有五个文件；不联网
.\.venv\Scripts\python.exe -X utf8 -m scripts.prepare_translation
$env:HF_HUB_OFFLINE='1'
.\run.ps1 serve
```

模型下载支持分段重试，五个文件全部通过大小和 SHA256 校验后再发布整个目录。已有目录即使损坏也不会被下载脚本覆盖。可以直接复制已验证的整个目录到另一台电脑的相同位置；无须把权重上传 GitHub。`data/models/` 已被 Git 忽略。

配置项：`VIDSCOPE_QUERY_TRANSLATION=opus-mt`（默认）；`none` 关闭中文翻译。`VIDSCOPE_TRANSLATION_MODEL_DIR` 可指定包含上述五个文件的本地目录。不支持填写远程模型名。缺少模型或运行库时，中文查询返回 503 和准备提示，英文仍可检索；不会把未翻译中文悄悄发给英文编码器。

## API、缓存和兼容性

沿用 `/api/search?q=...`，无需新增调用参数。`query` 保留原文，`normalized_query` 继续表示原文的规范化形式。新增 `retrieval_query` 返回实际交给 OpenCLIP 的文本，中文为模型译文；`notes` 标明本地翻译。单阶段和两阶段都使用同一翻译逻辑，相同中文的并发比较复用翻译结果。

翻译状态可在 `/api/system/stats` 的 `model.query_translation` 和 `config.query_translation` 查看；`config.query_language` 为 `zh,en` 或 `en`。视频编码版本和既有 512 维索引不变。查询缓存另外包含翻译版本和本地文件指纹，准备或更换翻译文件后不会继续使用旧查询结果。文件首次加载还会校验 SHA256。

不要将其他 CLIP 的多语言文本塔直接接到当前 LAION 图像特征上：即使都是 512 维，也不代表属于同一个训练得到的向量空间。

## 验证

本机最终验证结果（2026-12-11）：

- 后端完整测试 **160 项通过**，包含真实 CUDA OpenCLIP 上传处理、持久化与真实 OPUS-MT 中英文编码测试。
- 前端 **4 项测试通过**，Vue 生产构建通过；8000 端口实际提供的构建文件包含中英文输入和实际译文展示。
- 在既有 **94 条 READY 视频**上，以 12 条中文描述分别运行单阶段和两阶段，并与其实际英文译文对照，共 **48 次真实检索请求**通过。每组中文/对应英文的结果 ID 顺序和分数一致；缓存复用检查通过。
- 查询前后索引文件 SHA256 一致，没有重新处理或替换已有视频特征。翻译五个本地文件再次校验通过，权重目录被 Git 忽略。
- 检索明细在本机 `data/external/three_sources_20261211/bilingual_verification.json`（随素材保存在本地，不提交 Git）。Docker 配置已包含可选翻译依赖，但没有构建或运行容器。

这些是功能和一致性验证，不能直接作为中文检索准确率。小翻译模型仍可能误译未覆盖的短语，页面显示译文供检查。

普通测试使用模拟翻译，不访问网络、不依赖本机视频库。真实模型测试必须显式指定本地文件：

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:VIDSCOPE_TEST_OPENCLIP_WEIGHTS=(Resolve-Path data/models/open_clip_model.safetensors).Path
$env:VIDSCOPE_TEST_TRANSLATION_DIR=(Resolve-Path data/models/opus-mt-zh-en-ct2).Path
$env:VIDSCOPE_TEST_OPENCLIP_DEVICE='cuda'
.\.venv\Scripts\python.exe -X utf8 -m pytest tests/integration/test_bilingual_real.py -ra
```

真实测试核对中文与其实际英文译文的归一化向量一致，包含中英混合描述；这不等于人工标注的检索准确率评测。正式实验仍需另做相关性标注和 Recall@K、MRR 对比。
