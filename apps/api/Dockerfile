# 静的サイトの書き出しに使う画面を、イメージを作るときに一度だけビルドする（docs/development/static-shell-export.md）。
# Node を使うのはこのステージだけで、API の実行環境には入らない。
FROM node:26.15.0-alpine@sha256:df75aada7d777a1df91caffb68473c444bd6c9704280d878e6d66b4f638a58d3 AS shell-assets
WORKDIR /repo
# Node.js 25 以降は corepack を同梱しないので、package.json の packageManager と同じ版の pnpm を npm で入れる
RUN npm install -g --ignore-scripts pnpm@9.15.4
ENV NEXT_TELEMETRY_DISABLED=1

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
COPY packages/report-schema/package.json packages/report-schema/
COPY apps/public-viewer/package.json apps/public-viewer/
RUN pnpm install --frozen-lockfile

COPY packages/report-schema packages/report-schema
COPY apps/shared apps/shared
COPY apps/public-viewer apps/public-viewer

RUN node_modules/.bin/tsc --project packages/report-schema/tsconfig.json
# どちらも画面に埋め込まれるので、変えたら API のイメージを作り直す
ARG NEXT_PUBLIC_STATIC_EXPORT_BASE_PATH
ARG NEXT_PUBLIC_GA_MEASUREMENT_ID
ENV NEXT_PUBLIC_STATIC_EXPORT_BASE_PATH=${NEXT_PUBLIC_STATIC_EXPORT_BASE_PATH}
ENV NEXT_PUBLIC_GA_MEASUREMENT_ID=${NEXT_PUBLIC_GA_MEASUREMENT_ID}
RUN pnpm --filter @kouchou-ai/public-viewer build:shell

FROM python:3.12.16-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

WORKDIR /app

ARG ENVIRONMENT
ARG WITH_GPU=false

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        curl \
        build-essential \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv==0.13.17

# Copy API package files (context is repository root)
COPY apps/api/pyproject.toml apps/api/requirements.lock apps/api/requirements-dev.lock apps/api/README.md ./

# Copy and install analysis-core package
COPY packages/analysis-core /packages/analysis-core

# Install all dependencies in a single RUN to prevent torch from being installed
# multiple times across Docker layers, which causes significant image bloat.
# torch is resolved as a transitive dependency of analysis-core.
# For CPU mode, use the PyTorch CPU-only index as --extra-index-url so it takes
# priority over the primary PyPI index (uv searches extra indexes first).
RUN set -- "/packages/analysis-core[full]" && \
    if [ "$ENVIRONMENT" = "development" ]; then \
        set -- "$@" -r requirements-dev.lock; \
    else \
        set -- "$@" -r requirements.lock; \
    fi && \
    if [ "$WITH_GPU" != "true" ]; then \
        set -- --index-url https://pypi.org/simple/ \
               --extra-index-url https://download.pytorch.org/whl/cpu \
               --index-strategy unsafe-first-match "$@"; \
    fi && \
    echo "Installing dependencies (GPU=$WITH_GPU, ENV=$ENVIRONMENT)" && \
    uv pip install --no-cache --system "$@"

# compose.yaml は開発用に ./apps/api を /app へマウントするので、隠れないように /app の外に置く
COPY --from=shell-assets /repo/apps/public-viewer/out /shell-assets
ENV STATIC_SHELL_ASSETS_DIR=/shell-assets

# Copy application source
COPY apps/api/ .

# アプリケーションの実行
EXPOSE 8000
# 本番（Azure など）ではファイル監視（--reload）を使わない。ローカル開発のホットリロードは compose.yaml の command で有効にする
CMD ["python", "-m", "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
