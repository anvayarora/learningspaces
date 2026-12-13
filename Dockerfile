# LearnSpaces backend image. Build from the repository root:
#   docker build -t learnspaces-api:local .
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home app

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./

# The gated test harness is served by FastAPI at /test/classroom.
COPY test-harness/ ./test-harness/
ENV TEST_HARNESS_DIR=/app/test-harness

RUN chown -R app:app /app

USER 10001:10001

EXPOSE 8000

# One worker on purpose: the VPS has about 887 MiB of RAM.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"]
