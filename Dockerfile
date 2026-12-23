# The runtime needs only static assets. Keep Node native during cross-builds.
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS dashboard
WORKDIR /build/web
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund --ignore-scripts
COPY web/ ./
RUN npm run build

FROM python:3.13-slim-bookworm

LABEL org.opencontainers.image.title="AgentLens" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/yanjiang00/Agentlens"

WORKDIR /opt/agentlens
COPY requirements.txt LICENSE ./
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python -m pip check

ARG AGENTLENS_UID=1000
ARG AGENTLENS_GID=1000
RUN test "$AGENTLENS_UID" -gt 0 && test "$AGENTLENS_GID" -gt 0 \
    && groupadd --non-unique --gid "$AGENTLENS_GID" agentlens \
    && useradd --uid "$AGENTLENS_UID" --gid agentlens --create-home agentlens \
    && install -d -o agentlens -g agentlens -m 0700 /workspace /home/agentlens/.local/share/agentlens \
    && printf '%s\n' '#!/bin/sh' 'cd /opt/agentlens || exit 1' \
        'exec python -m agentlens --workspace /workspace "$@"' > /usr/local/bin/agentlens \
    && chmod 0755 /usr/local/bin/agentlens

COPY agentlens/ agentlens/
COPY --from=dashboard /build/agentlens/static agentlens/static/
COPY --from=dashboard /build/web/node_modules/@fontsource-variable/inter/LICENSE INTER-LICENSE
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER agentlens
WORKDIR /workspace
ENTRYPOINT ["agentlens"]
CMD ["serve"]
