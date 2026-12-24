# Built from the repository root: `docker compose build`, or by hand
# `docker build -f frontend/Dockerfile .` (see public_docs/Installation.md).
FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS build

RUN corepack enable
WORKDIR /app

COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY frontend/ ./
RUN pnpm build

# Caddy serves the SPA and proxies the API and worker surface. TLS is configuration rather than a
# second container: TRALALA_SITE_ADDRESS decides between plain HTTP and automatic HTTPS.
FROM caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0

COPY frontend/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
# The notice and the licences travel with every image, in the same place in both, and Caddy serves
# them as plain text under /licenses/ (Caddyfile).
COPY NOTICE LICENSE LICENSE-FREE-TRIAL /licenses/

EXPOSE 80 443

# The admin API is bound to the container's loopback, so this answers "is the configuration loaded
# and serving" whichever scheme TRALALA_SITE_ADDRESS selected.
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:2019/config/ || exit 1
