FROM python:3.12-slim

ARG DATA_RELEASE_URL=https://github.com/KuBaN658/running_clubs/releases/download/dashboard-data

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY dashboard/ dashboard/

RUN mkdir -p data dashboard/.cache \
    && curl -fL --retry 3 "$DATA_RELEASE_URL/runc.sqlite.gz" | gunzip > data/runc.sqlite \
    && curl -fL --retry 3 "$DATA_RELEASE_URL/dashboard.sqlite.gz" | gunzip > dashboard/.cache/dashboard.sqlite

RUN python -c "import sqlite3; from dashboard.build import prepare_athlete_search; prepare_athlete_search(sqlite3.connect('dashboard/.cache/dashboard.sqlite'))" \
    && gzip -k dashboard/static/vendor/plotly.min.js

ENV PYTHONUNBUFFERED=1

EXPOSE 10000

CMD ["python", "-m", "dashboard.server", "--host", "0.0.0.0", "--readonly"]
