# Build context: repo root (compose: context: .., dockerfile: infra/docker/frontend.Dockerfile)
FROM node:24.11-alpine AS base
# corepack cannot run the pnpm 12 binary release inside node:alpine, so pin pnpm via npm (keep in sync with packageManager)
RUN npm install -g pnpm@12.18.0
WORKDIR /app

FROM base AS deps
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
# Install from the host's pnpm store (the `pnpm-store` build context, see `make build`) instead of a
# BuildKit cache mount: BuildKit's GC drops cache mounts after 48h unused, which made every rebuild
# re-download ~100 MB on a metered link. The bind is writable but writes are discarded.
RUN --mount=type=bind,from=pnpm-store,target=/pnpm/store,rw \
    pnpm install --frozen-lockfile --prefer-offline --store-dir /pnpm/store

FROM base AS build
ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY frontend/ ./
RUN pnpm build

FROM node:24.11-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
RUN addgroup -S app && adduser -S app -G app
COPY --from=build --chown=app:app /app/public ./public
COPY --from=build --chown=app:app /app/.next/standalone ./
COPY --from=build --chown=app:app /app/.next/static ./.next/static
USER app
EXPOSE 3000
CMD ["node", "server.js"]
