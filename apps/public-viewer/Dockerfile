ARG REGISTRY=""
FROM ${REGISTRY}node:22.24.0-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS builder
WORKDIR /repo
RUN corepack enable
ARG NEXT_PUBLIC_API_BASEPATH
ARG NEXT_PUBLIC_PUBLIC_API_KEY
ARG NEXT_PUBLIC_SITE_URL
ARG API_BASEPATH
# next.config.ts は CSP をビルド時に組み立てるので、GA の許可もビルド時の値で決まる
ARG NEXT_PUBLIC_GA_MEASUREMENT_ID

ENV NEXT_PUBLIC_API_BASEPATH=${NEXT_PUBLIC_API_BASEPATH}
ENV NEXT_PUBLIC_PUBLIC_API_KEY=${NEXT_PUBLIC_PUBLIC_API_KEY}
ENV NEXT_PUBLIC_SITE_URL=${NEXT_PUBLIC_SITE_URL}
ENV API_BASEPATH=${API_BASEPATH}
ENV NEXT_PUBLIC_GA_MEASUREMENT_ID=${NEXT_PUBLIC_GA_MEASUREMENT_ID}
ENV NEXT_TELEMETRY_DISABLED=1

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
COPY packages/report-schema/package.json packages/report-schema/
COPY apps/public-viewer/package.json apps/public-viewer/
RUN pnpm install --frozen-lockfile

COPY packages/report-schema packages/report-schema
COPY apps/shared apps/shared
COPY apps/public-viewer apps/public-viewer

RUN node_modules/.bin/tsc --project packages/report-schema/tsconfig.json
RUN pnpm --filter @kouchou-ai/public-viewer build

FROM ${REGISTRY}node:22.24.0-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS runner
WORKDIR /repo
RUN corepack enable && corepack prepare pnpm@9.15.4 --activate
ARG NEXT_PUBLIC_API_BASEPATH
ARG NEXT_PUBLIC_PUBLIC_API_KEY
ARG NEXT_PUBLIC_SITE_URL
ARG API_BASEPATH

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV NEXT_PUBLIC_API_BASEPATH=${NEXT_PUBLIC_API_BASEPATH}
ENV NEXT_PUBLIC_PUBLIC_API_KEY=${NEXT_PUBLIC_PUBLIC_API_KEY}
ENV NEXT_PUBLIC_SITE_URL=${NEXT_PUBLIC_SITE_URL}
ENV API_BASEPATH=${API_BASEPATH}
ENV NEXT_DISABLE_FETCH_DURING_BUILD=true

COPY --from=builder /repo/package.json /repo/
COPY --from=builder /repo/pnpm-workspace.yaml /repo/
COPY --from=builder /repo/.npmrc /repo/
COPY --from=builder /repo/node_modules /repo/node_modules
COPY --from=builder /repo/packages/report-schema /repo/packages/report-schema
COPY --from=builder /repo/apps/shared /repo/apps/shared
COPY --from=builder /repo/apps/public-viewer /repo/apps/public-viewer
# Remove per-package node_modules/.bin shims whose relative paths point to the wrong location
# due to shamefully-hoist=true; pnpm's PATH injection falls back to /repo/node_modules/.bin/next
RUN rm -rf /repo/apps/public-viewer/node_modules

WORKDIR /repo/apps/public-viewer
RUN chmod +x ./entrypoint.sh

EXPOSE 3000
CMD ["sh", "./entrypoint.sh"]
