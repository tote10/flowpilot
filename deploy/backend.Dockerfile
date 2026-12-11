ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.10
FROM ${UV_IMAGE} AS uv
FROM python:3.12-alpine AS runtime
RUN apk upgrade --no-cache && apk add --no-cache tzdata font-dejavu

FROM runtime AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy
COPY backend/pyproject.toml backend/uv.lock backend/README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/src ./src
RUN uv sync --locked --no-dev --no-editable

FROM runtime
WORKDIR /app
ENV TEMPLATE_ROOT=/app/examples PDF_FONT_PATH=/usr/share/fonts/dejavu/DejaVuSans.ttf PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
COPY --from=build /app/.venv ./.venv
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY examples ./examples
USER 1000:1000
CMD ["uvicorn", "backend.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
