FROM python:3.12-slim AS build

COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim AS runtime

RUN useradd --create-home --uid 10001 app
COPY --from=build --chown=app:app /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
USER app
EXPOSE 8000

# The commit the image is built from, which GET /api/health reports: CI passes the SHA, the local
# stack passes "local". An image without one would be one the deploy cannot check (ADR 0026).
# Last, so a new SHA rebuilds and pushes only these layers, not the virtualenv.
ARG IMAGE_SHA
RUN test -n "$IMAGE_SHA" || { echo "build with --build-arg IMAGE_SHA" >&2; exit 1; }
ENV IMAGE_SHA=$IMAGE_SHA
LABEL org.opencontainers.image.source=https://github.com/KattyGZC/f1-strategy-agent \
      org.opencontainers.image.revision=$IMAGE_SHA

CMD ["uvicorn", "f1_strategy.adapters.http.app:production_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
