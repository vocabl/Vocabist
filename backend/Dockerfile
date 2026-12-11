# Vocabist API — production image for Google Cloud Run.
# Build context: backend/   (gcloud run deploy --source backend, or docker build backend)
FROM python:3.14-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# ffmpeg converts speaking-practice recordings (Android records AAC) to 16 kHz mono WAV in
# memory, through pipes only; nothing is written to disk (ai/speech_assessment.py).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# The production image has no MongoDB driver. WITH_LEGACY_MONGO=1 adds it, for the CI job that
# exercises the legacy repository; never set it for a deployed image.
ARG WITH_LEGACY_MONGO=0
COPY requirements.txt requirements-legacy-mongo.txt constraints.txt ./
# constraints.txt pins every transitive package to the versions CI tested.
RUN pip install --no-compile -r requirements.txt -c constraints.txt \
    && if [ "$WITH_LEGACY_MONGO" = "1" ]; then pip install --no-compile -r requirements-legacy-mongo.txt -c constraints.txt; fi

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
CMD ["sh", "-c", "exec uvicorn server:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 620 --no-access-log"]
