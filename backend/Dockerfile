# Built from the repository root: `docker compose build`, or by hand
# `docker build -f backend/Dockerfile .` (see public_docs/Installation.md).
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv/app

# The repository mirror (provider git_https) runs git: ls-remote, clone, fetch, archive and the
# mirror's hygiene, never anything from a repository. Nothing else in the image uses it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/tools ./tools
# The typed rows the application imports are generated from the migrations here, and every SQL
# statement is checked against them, so an image cannot be built from an inconsistent tree.
RUN python -m tools.dbgen

RUN useradd --create-home --uid 10001 tralala \
    && mkdir -p /data \
    && chown -R tralala:tralala /data /srv/app
USER tralala

ENV TRALALA_DATA_DIR=/data

# The notice and the licences travel with every image, in the same place in both.
COPY NOTICE LICENSE LICENSE-FREE-TRIAL /licenses/

# The build stamp: the commit and its date, "2334d0f1a2b3 2026-12-03", and nothing else. The log
# page, every exported log file and the startup line name it; without it the build is "unknown".
# Set it with --build-arg TRALALA_BUILD="$(git log -1 --format='%h %cs')". It comes last, so a
# new stamp rebuilds no other layer.
ARG TRALALA_BUILD=""
ENV TRALALA_BUILD=${TRALALA_BUILD}

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3).status == 200 else 1)"

CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header"]
