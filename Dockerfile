# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.13.15 AS uv

FROM debian:bookworm-slim AS base
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /uvx /usr/local/bin/
ENV UV_PYTHON_INSTALL_DIR=/python \
    UV_PYTHON_PREFERENCE=only-managed \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_BUILD=1 \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv uv python install
COPY pyproject.toml uv.lock ./

FROM base AS dev
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-project
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen
RUN mkdir -p /data && chmod 1777 /data

FROM base AS build
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable
RUN mkdir /data

FROM gcr.io/distroless/cc-debian12:nonroot AS runtime
COPY --from=build /python /python
COPY --from=build /opt/venv /opt/venv
COPY --from=build --chown=65532:65532 /data /data
WORKDIR /app
COPY pyproject.toml ./
COPY migrations ./migrations
ENV PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONUNBUFFERED=1 \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
USER nonroot
EXPOSE 8080
CMD ["/opt/venv/bin/reader", "run"]
