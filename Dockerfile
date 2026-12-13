# 可部署性：单镜像、无外部服务依赖、数据通过卷挂载
FROM node:24-slim AS frontend-build
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VIDSCOPE_DATA_DIR=/app/data \
    VIDSCOPE_HOST=0.0.0.0

WORKDIR /app
RUN apt-get update \
 && apt-get install -y --no-install-recommends libglib2.0-0 curl \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-openclip.txt requirements-translation.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Explicit opt-in during a FUTURE build; never downloads model weights.
# Validate a compatible torch/torchvision/OpenCLIP combination before release.
ARG INSTALL_MODEL_RUNTIME=0
RUN if [ "$INSTALL_MODEL_RUNTIME" = "1" ]; then pip install --no-cache-dir -r requirements-openclip.txt -r requirements-translation.txt; fi

COPY backend ./backend
COPY frontend ./frontend
COPY --from=frontend-build /frontend/dist ./frontend/dist
COPY scripts ./scripts
COPY experiments ./experiments
COPY run.sh .env.example ./
RUN chmod +x run.sh && mkdir -p /app/data

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/health/live || exit 1

CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
