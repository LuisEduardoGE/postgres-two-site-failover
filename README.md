# Postgres two-site failover lab

**Flood a data centre on your laptop. With the votes in two sites, Postgres does not fail over. Move one vote to a third site and it does.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)
![Postgres 17](https://img.shields.io/badge/Postgres-17-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Patroni 4.1.6](https://img.shields.io/badge/Patroni-4.1.6-2b6cb0?style=flat-square)
![etcd 3.5](https://img.shields.io/badge/etcd-3.5-419EDA?style=flat-square&logo=etcd&logoColor=white)

Two Postgres servers, synchronous replication, automatic failover with [Patroni](https://patroni.github.io/latest/),
and three [etcd](https://etcd.io/) nodes that hold the vote. Each "site" is a Docker network.

## Run it

You need Docker and Python 3.12. Nothing else to install.

```bash
python lab.py demo two-sites      # the replica refuses to take over
python lab.py demo three-sites    # same flood, one vote moved: it takes over
python lab.py demo link-cut       # nothing breaks, and a healthy primary steps down
```

Each demo cleans up after itself. The first run builds an image.

## The only difference

| Layout | Site 1 | Site 2 | Site 3 |
|---|---|---|---|
| `two-sites` | Postgres primary, 2 votes | Postgres replica, 1 vote | |
| `three-sites` | Postgres primary, 1 vote | Postgres replica, 1 vote | 1 vote, no data |

Same two Postgres servers, same three votes. Compare [compose.two-sites.yaml](compose.two-sites.yaml) with
[compose.three-sites.yaml](compose.three-sites.yaml): only `etcd2` moves.

## What happens

Output from one run on 18 December 2026. Your seconds will differ a little.

Two sites, site 1 flooded:

```text
90 s later, pg2 has not taken over.

Rows on pg2:
  paid before the flood

INSERT on pg2:
  ERROR:  cannot execute INSERT in a read-only transaction
```

Three sites, same flood:

```text
pg2 took over after 38 s.

Rows on pg2:
  paid before the flood

INSERT on pg2:
  saved
```

Two sites, primary in site 2, link between the sites cut:

```text
pg2 stepped down after 20 s.
INSERT sent to pg2 right after the cut: never confirmed.
pg1 took over after 35 s.
pg2 came back read-only after 57 s.
```

## Step by step

```bash
python lab.py up two-sites
python lab.py status two-sites
python lab.py flood two-sites
python lab.py status two-sites
python lab.py down two-sites
```

With `three-sites`, wait about 40 seconds after the flood before you ask for the status: the old primary's lock has to
expire first. `cut-link` works the same way, but after `up` the primary is in site 1, on the side with the majority, so
nothing steps down. `demo link-cut` moves it to site 2 first.

## Tests

```bash
make install
make test
```

- `tests/test_flood.py` floods site 1 in both layouts. In the two-site test it then brings back **one vote and no
  Postgres**, and the replica takes over: the missing vote was the only thing in the way.
- `tests/test_link_cut.py` cuts the link with the primary on the minority side. That primary confirms no write on its own,
  steps down, and the two sites are never seen with a primary each.
- The three-site test is also the control for the two-site one. Without it, "the replica did not take over" could just
  mean the lab is broken.

## What this is not

- A production setup. The database has no passwords, and everything runs on one machine.
- A measurement. The seconds come from Patroni's default timings (`ttl` 30, `loop_wait` 10, `retry_timeout` 10), and
  there is no distance between the sites, so it says nothing about latency.
- Complete split-brain protection. A primary steps down only while Patroni itself is running. Patroni's answer to a
  frozen Patroni is a [watchdog](https://patroni.github.io/latest/watchdog.html), which this lab does not set up.
- A full failover. Your applications also have to find the new primary. That part is not here.

## Read more

- Patroni: [HA in multiple data centres](https://patroni.github.io/latest/ha_multi_dc.html)
- Patroni: [replication modes](https://patroni.github.io/latest/replication_modes.html)
- etcd: [FAQ on cluster size](https://etcd.io/docs/v3.5/faq/)

## License

[MIT](LICENSE)
