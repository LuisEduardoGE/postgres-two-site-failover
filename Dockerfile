FROM postgres:17.12-bookworm

# Patroni comes from the PostgreSQL project's own apt repository. The archive
# keeps old versions, so this exact pin still installs after newer releases.
RUN echo "deb [signed-by=/usr/local/share/keyrings/postgres.gpg.asc]" \
      "http://apt-archive.postgresql.org/pub/repos/apt bookworm-pgdg-archive main" \
      > /etc/apt/sources.list.d/pgdg-archive.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      patroni=4.1.6-2.pgdg12+1 python3-etcd \
 && rm -rf /var/lib/apt/lists/* \
 && install -d -o postgres -g postgres -m 700 /pgdata

COPY patroni.yml /etc/patroni.yml
USER postgres
ENTRYPOINT ["patroni", "/etc/patroni.yml"]
CMD []
