FROM node:26-bookworm-slim AS dependencies
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci

FROM dependencies AS build
COPY frontend/ ./
COPY locales/ /app/locales/

ENV NEXT_TELEMETRY_DISABLED=1
RUN DOCKER_BUILD=1 npm run build

FROM node:26-bookworm-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000

COPY --from=build --chown=node:node /app/frontend/.next/standalone/ ./
COPY --from=build --chown=node:node /app/frontend/.next/static/ ./frontend/.next/static/
COPY --from=build --chown=node:node /app/frontend/public/ ./frontend/public/

USER node
EXPOSE 3000
CMD ["node", "frontend/server.js"]
