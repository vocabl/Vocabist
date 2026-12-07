# Vocabist API — production image for Google Cloud Run.
# Build context: backend/   (gcloud run deploy --source backend, or docker build backend)
FROM python:3.14-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt constraints.txt ./
# constraints.txt pins every transitive package to the versions CI tested.
RUN pip install --no-compile -r requirements.txt -c constraints.txt

COPY . .

# Run as an unprivileged user. AI runtime state (model status, usage, jobs) goes to
# a writable temp dir; Cloud Run's filesystem is ephemeral per instance.
RUN useradd --system --uid 10001 --no-create-home vocabist \
    && mkdir -p /tmp/vocabist-ai-state \
    && chown -R vocabist /tmp/vocabist-ai-state
USER vocabist
ENV VOCABIST_AI_STATE_DIR=/tmp/vocabist-ai-state \
    PORT=8080

EXPOSE 8080

# One worker per instance: Cloud Run scales instances horizontally, and the AI state
# store and translation cache are per-process. --timeout-keep-alive above the Google
# front end's 600 s idle timeout avoids dropped keep-alive connections.
#
# --no-proxy-headers (SEC-02): the server must NOT rewrite the client address from
# X-Forwarded-For. With `--forwarded-allow-ips='*'` it took the FIRST entry, which any caller
# can forge, so every per-IP rate limit could be bypassed. The application derives the client
# IP itself (backend/rate_limit.py client_ip): it counts TRUSTED_PROXY_HOPS entries from the
# right, which only our own proxy can have written. Do not re-enable proxy headers.
CMD ["sh", "-c", "exec uvicorn server:app --host 0.0.0.0 --port ${PORT} --no-proxy-headers --timeout-keep-alive 620 --no-access-log"]
