# Build context: the repository root.
FROM node:24.24.0-trixie-slim AS dependencies
ENV NG_CLI_ANALYTICS=false npm_config_update_notifier=false
WORKDIR /app/apps/web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM dependencies AS development
COPY services/api/openapi /app/services/api/openapi
# The app shows the setup guide from its own build.
COPY docs/guide.md /app/docs/guide.md
COPY apps/web ./
EXPOSE 8080
CMD ["npm", "start"]

FROM development AS build
RUN npm run build

FROM caddy:2.11.7-alpine AS production
COPY infra/caddy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/apps/web/dist/filamentry-web/browser /srv
# The proxy listens on 8080, so it needs neither root nor the bind capability of the base image.
RUN setcap -r /usr/bin/caddy
USER 65534:65534
ENV XDG_CONFIG_HOME=/tmp XDG_DATA_HOME=/tmp
EXPOSE 8080
