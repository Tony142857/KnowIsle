# syntax=docker/dockerfile:1
# 知屿应用镜像：Stage 1 预编译前端 Tailwind CSS；Stage 2 应用（Gunicorn+Uvicorn）与 worker（ARQ）共用
# 基础镜像均按 digest 钉死，保证团队构建一致

FROM node:22-alpine@sha256:fe4f6d74e20370acb04ad889077d14d0f64a9c8ea6a42bc60cddf1e844699914 AS frontend-builder
WORKDIR /build/frontend
RUN npm config set registry https://registry.npmmirror.com
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
COPY app/web/templates /build/app/web/templates
COPY app/web/static/js /build/app/web/static/js
RUN mkdir -p /build/app/web/static/dist && npm run build

FROM python:3.12-slim@sha256:2f17fc044b579bab302c2e8054d3a686e2cb9a83de48e70534b94cd8ebbe06a9

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/srv/knowisle \
    # v1.0 非 root 运行：HF 模型缓存与 HOME 统一定位到工作目录（LibreOffice 需要可写 HOME）
    HF_HOME=/srv/knowisle/.cache/huggingface \
    HOME=/srv/knowisle

WORKDIR /srv/knowisle

# LibreOffice：Office 文档异步转 PDF 预览（workers/parse_worker，§7.1）
# fonts-noto-cjk：转换中文文档时避免缺字
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
    curl \
    libreoffice-impress \
    libreoffice-writer \
    fonts-noto-cjk \
 && rm -rf /var/lib/apt/lists/*
# 其他机器全新构建如嫌 apt 慢，可在上面 RUN 前加一行切换 Debian 镜像源：
# RUN sed -i 's|http://deb.debian.org|https://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list.d/debian.sources

# pip 使用清华镜像加速（仅改下载源，不改变依赖内容）
ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

COPY requirements.txt requirements-ml.txt ./
RUN pip install -r requirements.txt \
 && pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.2" \
 && pip install -r requirements-ml.txt

# 预下载本地 Embedding 模型 bge-small-zh-v1.5（构建期经 hf-mirror 镜像站拉取，
# 烘焙进镜像后运行时可完全离线加载，见 compose 中 HF_HUB_OFFLINE=1；
# 落盘到 HF_HOME=/srv/knowisle/.cache/huggingface，非 root 用户可直接读取）
RUN HF_ENDPOINT=https://hf-mirror.com python -c \
    "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-zh-v1.5')"

COPY . .
COPY --from=frontend-builder /build/app/web/static/dist/app.css /srv/knowisle/app/web/static/dist/app.css
COPY --from=frontend-builder /build/app/web/static/dist/fx.min.js /srv/knowisle/app/web/static/dist/fx.min.js

# v1.0 安全收尾：应用以非 root 用户运行（app/worker 共用）；/srv/knowisle 整体归属 app
RUN groupadd --system app \
 && useradd --system --gid app --home-dir /srv/knowisle app \
 && chown -R app:app /srv/knowisle
USER app

EXPOSE 8000
CMD ["gunicorn", "app.main:app", "-k", "uvicorn.workers.UvicornWorker", "-w", "4", "-b", "0.0.0.0:8000"]
