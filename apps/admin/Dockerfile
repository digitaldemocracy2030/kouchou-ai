FROM node:26.15.0-alpine@sha256:df75aada7d777a1df91caffb68473c444bd6c9704280d878e6d66b4f638a58d3 AS builder

WORKDIR /repo
# Node.js 25 以降は corepack を同梱しないので、package.json の packageManager と同じ版の pnpm を npm で入れる
RUN npm install -g --ignore-scripts pnpm@9.15.4

ARG NEXT_PUBLIC_CLIENT_BASEPATH
ARG NEXT_PUBLIC_ADMIN_API_KEY
ARG NEXT_PUBLIC_API_BASEPATH
ARG API_BASEPATH
ARG CLIENT_STATIC_BUILD_BASEPATH
ARG NEXT_PUBLIC_STATIC_SITE_BUILDER_BASEPATH
ARG NEXT_PUBLIC_USE_AZURE
# 作成フォームの LocalLLM アドレスの初期値。クライアントで使うのでビルド時の値が埋め込まれる
ARG NEXT_PUBLIC_LOCAL_LLM_ADDRESS
# next.config.ts は CSP をビルド時に組み立てるので、GA の許可もビルド時の値で決まる
ARG NEXT_PUBLIC_ADMIN_GA_MEASUREMENT_ID

ENV NEXT_PUBLIC_CLIENT_BASEPATH=${NEXT_PUBLIC_CLIENT_BASEPATH}
ENV NEXT_PUBLIC_ADMIN_API_KEY=${NEXT_PUBLIC_ADMIN_API_KEY}
ENV NEXT_PUBLIC_API_BASEPATH=${NEXT_PUBLIC_API_BASEPATH}
ENV CLIENT_STATIC_BUILD_BASEPATH=${CLIENT_STATIC_BUILD_BASEPATH}
ENV NEXT_PUBLIC_STATIC_SITE_BUILDER_BASEPATH=${NEXT_PUBLIC_STATIC_SITE_BUILDER_BASEPATH}
ENV NEXT_PUBLIC_USE_AZURE=${NEXT_PUBLIC_USE_AZURE}
ENV NEXT_PUBLIC_LOCAL_LLM_ADDRESS=${NEXT_PUBLIC_LOCAL_LLM_ADDRESS}
ENV NEXT_PUBLIC_ADMIN_GA_MEASUREMENT_ID=${NEXT_PUBLIC_ADMIN_GA_MEASUREMENT_ID}

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
COPY packages/report-schema/package.json packages/report-schema/
COPY apps/admin/package.json apps/admin/
COPY apps/public-viewer/package.json apps/public-viewer/
COPY apps/static-site-builder/package.json apps/static-site-builder/
RUN pnpm install --frozen-lockfile

COPY packages/report-schema packages/report-schema
COPY apps/shared apps/shared
COPY apps/admin apps/admin

ENV NEXT_DISABLE_FETCH_DURING_BUILD=true

RUN node_modules/.bin/tsc --project packages/report-schema/tsconfig.json
RUN pnpm --filter @kouchou-ai/admin build

# 本番環境用イメージ
FROM node:26.15.0-alpine@sha256:df75aada7d777a1df91caffb68473c444bd6c9704280d878e6d66b4f638a58d3 AS runner

WORKDIR /repo

ARG NEXT_PUBLIC_CLIENT_BASEPATH
ARG NEXT_PUBLIC_ADMIN_API_KEY
ARG NEXT_PUBLIC_API_BASEPATH
ARG API_BASEPATH
ARG CLIENT_STATIC_BUILD_BASEPATH
ARG NEXT_PUBLIC_STATIC_SITE_BUILDER_BASEPATH
ARG NEXT_PUBLIC_USE_AZURE
ARG NEXT_PUBLIC_LOCAL_LLM_ADDRESS

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=4000

ENV NEXT_PUBLIC_CLIENT_BASEPATH=${NEXT_PUBLIC_CLIENT_BASEPATH}
ENV NEXT_PUBLIC_ADMIN_API_KEY=${NEXT_PUBLIC_ADMIN_API_KEY}
ENV NEXT_PUBLIC_API_BASEPATH=${NEXT_PUBLIC_API_BASEPATH}
ENV API_BASEPATH=${API_BASEPATH}
ENV CLIENT_STATIC_BUILD_BASEPATH=${CLIENT_STATIC_BUILD_BASEPATH}
ENV NEXT_PUBLIC_STATIC_SITE_BUILDER_BASEPATH=${NEXT_PUBLIC_STATIC_SITE_BUILDER_BASEPATH}
ENV NEXT_PUBLIC_USE_AZURE=${NEXT_PUBLIC_USE_AZURE}
ENV NEXT_PUBLIC_LOCAL_LLM_ADDRESS=${NEXT_PUBLIC_LOCAL_LLM_ADDRESS}

# standalone output includes a minimal server and only the required runtime node_modules
COPY --from=builder /repo/apps/admin/.next/standalone ./
COPY --from=builder /repo/apps/admin/.next/static ./apps/admin/.next/static
COPY --from=builder /repo/apps/admin/public ./apps/admin/public

EXPOSE 4000
CMD ["node", "apps/admin/server.js"]
