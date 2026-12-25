# postgis/postgis:16 publishes amd64 only, so build on the multi-arch postgres:16
# image and add PostGIS and pgvector from the PGDG apt repository it already uses.
# Pinned to a digest; Dependabot (.github/dependabot.yml) proposes updates.
FROM postgres:16@sha256:8c56a5f8982cf54400049fdfa1887ac6c3894f9a3c2e1c96646a69a7b9751084

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        postgresql-16-postgis-3 \
        postgresql-16-pgvector \
    && rm -rf /var/lib/apt/lists/*
