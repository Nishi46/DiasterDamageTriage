# postgis/postgis:16 publishes amd64 only, so build on the multi-arch postgres:16
# image and add PostGIS and pgvector from the PGDG apt repository it already uses.
# Pinned to a digest; Dependabot (.github/dependabot.yml) proposes updates.
FROM postgres:18@sha256:5bf055c7e002b432aea71501b03b09c53097f68e4456a87529efb48637fae579

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        postgresql-16-postgis-3 \
        postgresql-16-pgvector \
    && rm -rf /var/lib/apt/lists/*
