FROM node:26.15.0-alpine@sha256:df75aada7d777a1df91caffb68473c444bd6c9704280d878e6d66b4f638a58d3 AS builder

WORKDIR /repo
# Node.js 25 以降は corepack を同梱しないので、package.json の packageManager と同じ版の pnpm を npm で入れる
RUN npm install -g --ignore-scripts pnpm@9.15.4

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
COPY packages/report-schema/package.json packages/report-schema/
COPY apps/static-site-builder/package.json apps/static-site-builder/
COPY apps/public-viewer/package.json apps/public-viewer/
RUN pnpm install --frozen-lockfile

COPY packages/report-schema packages/report-schema
COPY apps/static-site-builder apps/static-site-builder
COPY apps/shared apps/shared
COPY apps/public-viewer apps/public-viewer

RUN node_modules/.bin/tsc --project packages/report-schema/tsconfig.json
RUN node_modules/.bin/tsc --project apps/static-site-builder/tsconfig.json

FROM node:26.15.0-alpine@sha256:df75aada7d777a1df91caffb68473c444bd6c9704280d878e6d66b4f638a58d3 AS runner

WORKDIR /repo
# Node.js 25 以降は corepack を同梱しないので、package.json の packageManager と同じ版の pnpm を npm で入れる
RUN npm install -g --ignore-scripts pnpm@9.15.4
ARG NEXT_PUBLIC_API_BASEPATH
ARG NEXT_PUBLIC_PUBLIC_API_KEY
ARG NEXT_PUBLIC_SITE_URL
ARG API_BASEPATH

ENV NEXT_PUBLIC_API_BASEPATH=${NEXT_PUBLIC_API_BASEPATH}
ENV NEXT_PUBLIC_PUBLIC_API_KEY=${NEXT_PUBLIC_PUBLIC_API_KEY}
ENV NEXT_PUBLIC_SITE_URL=${NEXT_PUBLIC_SITE_URL}
ENV API_BASEPATH=${API_BASEPATH}

ENV NEXT_TELEMETRY_DISABLED=1
ENV NEXT_DISABLE_FETCH_DURING_BUILD=true
ENV NODE_ENV=production

# Copy only the files needed at runtime; exclude TypeScript source and lock files
COPY --from=builder /repo/package.json /repo/pnpm-workspace.yaml /repo/.npmrc ./
COPY --from=builder /repo/node_modules ./node_modules
COPY --from=builder /repo/packages ./packages
COPY --from=builder /repo/apps/shared ./apps/shared
COPY --from=builder /repo/apps/public-viewer ./apps/public-viewer
# Remove per-package node_modules/.bin shims whose relative paths point to the wrong location
# due to shamefully-hoist=true; pnpm's PATH injection falls back to /repo/node_modules/.bin/next
RUN rm -rf apps/public-viewer/node_modules
COPY --from=builder /repo/apps/static-site-builder/package.json ./apps/static-site-builder/
COPY --from=builder /repo/apps/static-site-builder/dist ./apps/static-site-builder/dist
COPY ./apps/api/public /repo/apps/api/public

WORKDIR /repo/apps/static-site-builder
EXPOSE 3200
CMD ["node", "dist/index.js"]
