# The viewer app (frontend/), built into the package before it is installed.
FROM node:22-slim AS viewer
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN mkdir -p /src/kobo_dash && npm run build

# Build: install the locked dependencies, then the project, into /app/.venv.
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY README.md ./
COPY src ./src
COPY --from=viewer /src/kobo_dash/viewer ./src/kobo_dash/viewer
RUN uv sync --frozen --no-dev --no-editable

# Run: the venv and the migrations, as a non-root user.
FROM python:3.12-slim
RUN useradd --system --uid 10001 --no-create-home app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8080
USER app
EXPOSE 8080
CMD ["python", "-m", "kobo_dash"]
