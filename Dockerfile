# syntax=docker/dockerfile:1

# ---- build stage: install the package into a virtual environment ----
FROM python:3.14-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /build
COPY pyproject.toml ./
COPY src ./src
RUN pip install .

# ---- runtime stage: only the installed environment, no sources or build files ----
FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    CHAT_HOST=0.0.0.0 \
    CHAT_PORT=9000

RUN useradd --no-create-home --uid 10001 chat
COPY --from=builder /opt/venv /opt/venv

USER 10001
EXPOSE 9000
CMD ["python", "-m", "server"]
