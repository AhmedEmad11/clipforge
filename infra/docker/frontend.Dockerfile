# Build context: repo root (compose: context: .., dockerfile: infra/docker/frontend.Dockerfile)
FROM node:24.11-alpine AS base
# corepack cannot run the pnpm 12 binary release inside node:alpine, so pin pnpm via npm (keep in sync with packageManager)
RUN npm install -g pnpm@12.18.0
WORKDIR /app

FROM base AS deps
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
# The cache mount is a different filesystem from /app, so pnpm would silently put its store on
# /app's disk instead (and re-download every package each build). Point it at the mount explicitly.
RUN --mount=type=cache,id=clipforge-pnpm-store,target=/pnpm/store pnpm install --frozen-lockfile --store-dir /pnpm/store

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
