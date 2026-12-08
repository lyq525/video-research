#!/usr/bin/env bash
# 一键启动（可部署性）：
#   ./run.sh          启动 Web 服务
#   ./run.sh setup    导入已准备的语料；不安装依赖，不下载数据/权重
#   ./run.sh demo     与 serve 相同，不隐式触发 setup
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
HOST="${VIDSCOPE_HOST:-127.0.0.1}"
PORT="${VIDSCOPE_PORT:-8000}"
PER_CONCEPT="${VIDSCOPE_PER_CONCEPT:-6}"

setup() {
  MANIFEST="${VIDSCOPE_MANIFEST:-data/corpus/manifest.json}"
  if [ ! -f "$MANIFEST" ]; then
    echo "请先准备视频与 manifest.json，再设置 VIDSCOPE_MANIFEST；此命令不自动下载。"
    exit 1
  fi
  if [ "${VIDSCOPE_ENCODER:-openclip}" = openclip ]; then
    "$PYTHON" -c 'from backend.config import Settings; from backend.services.model_provider import ModelProvider; ModelProvider(Settings.from_env(), None).require()'
  fi
  echo "==> 导入语料并计算特征"
  "$PYTHON" scripts/import_corpus.py --manifest "$MANIFEST"
  if [ "${VIDSCOPE_ENCODER:-openclip}" = local ]; then
    echo "==> 训练 legacy 概念模型"
    "$PYTHON" scripts/train_model.py --cv
  fi
  echo "==> 重建索引"
  "$PYTHON" scripts/reindex.py
  echo "==> 完成"
}

case "${1:-serve}" in
  setup) setup ;;
  demo) ;;
  serve) ;;
  *) echo "usage: ./run.sh [setup|demo]"; exit 1 ;;
esac

echo "==> 启动 http://${HOST}:${PORT}"
exec "$PYTHON" -m uvicorn backend.main:app --host "$HOST" --port "$PORT"
