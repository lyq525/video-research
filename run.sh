#!/usr/bin/env bash
# 一键启动（可部署性）：
#   ./run.sh          启动 Web 服务
#   ./run.sh setup    首次准备：安装依赖 -> 抓取语料 -> 导入 -> 训练 -> 建索引
#   ./run.sh demo     在已有数据上启动（先兜底执行 setup 的必要步骤）
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
HOST="${VIDSCOPE_HOST:-127.0.0.1}"
PORT="${VIDSCOPE_PORT:-8000}"
PER_CONCEPT="${VIDSCOPE_PER_CONCEPT:-6}"

setup() {
  echo "==> 安装依赖"
  "$PYTHON" -m pip install -q -r requirements.txt
  if [ ! -f data/corpus/manifest.json ]; then
    echo "==> 抓取演示语料（Mixkit，约 180MB；可用 VIDSCOPE_PER_CONCEPT 调小）"
    "$PYTHON" scripts/fetch_corpus.py --per-concept "$PER_CONCEPT" --resolution 360
  fi
  echo "==> 导入语料并计算特征"
  "$PYTHON" scripts/import_corpus.py
  echo "==> 训练本地语义模型"
  "$PYTHON" scripts/train_model.py --cv
  echo "==> 重建索引"
  "$PYTHON" scripts/reindex.py
  echo "==> 完成"
}

case "${1:-serve}" in
  setup) setup ;;
  demo) [ -f data/model/local_encoder.npz ] || setup ;;
  serve) ;;
  *) echo "usage: ./run.sh [setup|demo]"; exit 1 ;;
esac

echo "==> 启动 http://${HOST}:${PORT}"
exec "$PYTHON" -m uvicorn backend.main:app --host "$HOST" --port "$PORT"