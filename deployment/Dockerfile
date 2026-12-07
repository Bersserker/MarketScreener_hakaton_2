FROM ghcr.io/astral-sh/uv:0.13.13 AS uv
FROM python:3.12.16-slim
COPY --from=uv /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-default-groups
COPY src ./src
ENV MS_MODEL_DIR=/models MS_STATE_PATH=/state/direction.sqlite
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "src.service.app:from_env", "--factory", "--host", "0.0.0.0"]
