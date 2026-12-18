---
title: "I Flooded a Data Centre on My Laptop. Postgres Didn't Fail Over"
description: "The replica had every row and still refused to take over. The fix was moving one vote, with no extra server."
tags: postgres, docker, devops, database
---

![Under the headline "I flooded a data centre on my laptop. Postgres didn't fail over", a terminal says that 90 seconds later pg2 has not taken over, and an INSERT fails with: cannot execute INSERT in a read-only transaction](cover.png)

Nobody got wet. My two data centres are five Docker containers, and the flood is one command that kills three of the five.

I built it to test something that sounds safe: two data centres, a copy of the database in each, automatic failover. Lose
one building and the other takes over. That's what the second building is for.

So I flooded site 1 and waited.

```text
90 s later, pg2 has not taken over.

Rows on pg2:
  paid before the flood

INSERT on pg2:
  ERROR:  cannot execute INSERT in a read-only transaction
```

The surviving server was healthy. It had every row. It would not take a single write.

## Two sites, three votes

The lab runs Postgres 17 with [Patroni](https://patroni.github.io/latest/), which does the automatic failover. Patroni
doesn't decide alone. It keeps a lock in etcd, a small store spread over three nodes. Only the server holding that lock
may be the primary, and the lock expires after 30 seconds unless its holder renews it.

etcd accepts a change only when more than half of its nodes agree, so each etcd node is one vote. Three votes, so two
must agree. With two buildings, one of them has to hold two:

- **Site 1:** the primary, and 2 votes.
- **Site 2:** the replica, and 1 vote.

Site 1 floods and two votes go with it. Site 2 has 1 of 3. The lock can't change hands, so nobody becomes primary.

Moving the second vote to site 2 only changes which building you can't lose. A fourth vote doesn't help either: with two
on each side, losing a building leaves 2 of 4, and more than half of 4 is 3.

![Two layouts after site 1 floods. Two sites: site 1 is lost with the primary and 2 votes, site 2 has the replica and 1 vote of 3, so the replica stays read-only. Three sites: site 1 is lost with the primary and 1 vote, site 2 has 1 vote and site 3 has 1 vote, which makes 2 of 3, so the replica takes over](layouts.png)

## Safe and up are two different promises

I had turned synchronous replication on. While the replica is healthy, a commit waits until the other site has the row
too, so the flood lost nothing that had been confirmed. On paper, that's "zero data loss", and it was true.

The database was also down, and it would have stayed down until a vote came back or somebody stepped in. Zero data loss says what you still
have after the flood. It doesn't say who is allowed to use it.

## Why refusing is the right answer

It's tempting to call this a bug. Site 2 can see that site 1 is gone, so why not take over?

Because it can't see that. It sees silence, and a flooded building and a cut cable sound the same. So I tried the cable.
I moved the primary to site 2, cut the link between the sites and left every server running:

```text
pg2 stepped down after 20 s.
INSERT sent to pg2 right after the cut: never confirmed.
pg1 took over after 35 s.
pg2 came back read-only after 57 s.
```

Nothing in site 2 was broken. Its writes hung from the first second, because each one was waiting for the copy in
site 1, and then its primary stepped down.

It was right to: 15 seconds later, site 1 had its own primary. If site 2 had guessed "they must be dead", stopped
waiting for site 1 and carried on, there would have been two primaries accepting different rows, and no clean way to
merge them.

![Timeline after the link is cut with the primary in site 2. At 0 seconds the link is cut and every server keeps running. Writes on pg2 hang at once. At 20 seconds pg2 steps down because it sees 1 vote of 3. At 35 seconds pg1 in site 1 takes over with 2 votes of 3. At 57 seconds pg2 is back as a read-only server](link-cut.png)

## The fix is one vote in another place

I didn't add a server. I moved one etcd node out of site 1 and into a third site:

```yaml
# compose.two-sites.yaml
services:
  etcd2:
    networks: [site1, link]
```

```yaml
# compose.three-sites.yaml
services:
  etcd2:
    networks: [site3, link]
```

Same flood:

```text
pg2 took over after 38 s.

Rows on pg2:
  paid before the flood

INSERT on pg2:
  saved
```

Site 3 has no copy of the database. It only votes. Now no building holds more than one vote, so losing any one of them
leaves two.

None of this is my discovery. Patroni's documentation has
[a page on multiple data centres](https://patroni.github.io/latest/ha_multi_dc.html) that says the vote has to span at
least three sites. What I wanted was to see it happen, on a machine I could break.

## My lab nearly proved it for the wrong reason

The first time I ran the three-site version, the replica refused there too.

The vote wasn't the problem. I was flooding too early. Postgres reported the replica as in sync, and my script killed
site 1 within a second. Patroni promotes a replica only if its own record in etcd says that replica is safe, and it
wrote that record about two seconds after Postgres did in my logs. Until then it was right to refuse, in any layout.

The two-site test would have passed either way. "The replica didn't take over" is also what a broken lab looks like. Two
checks now keep it honest:

1. **A control.** The three-site test does the same thing and must fail over, in less time than I watch the two-site
   replica for.
2. **The missing piece, alone.** After 90 seconds of refusing, the two-site test starts one vote again, with no Postgres
   behind it. The replica takes over, so the vote was the only thing in the way.

```python
while time.monotonic() - flooded < HOLD_SECONDS:
    assert lab.state("pg2") == "read-only"
    time.sleep(1)
```

## What I would ask about any two-site design

1. **Where are the votes?** Count them per building, then cross out one building at a time.
2. **Are the zones separate buildings?** Two zones in one building flood together.
3. **Where could a third vote live?** It stores no customer data and needs little. Another office or a small cloud
   machine may be enough.
4. **If there is no third place, who promotes the replica by hand?** Write down how they make sure the old primary is
   really off first.
5. **Has anyone tried it?** Switch a site off on purpose, before the weather does.

The lab has limits. Everything runs on one laptop, so it says nothing about distance or speed, and it doesn't cover how
your applications find the new primary. After the failover there is only one copy of the data until site 1 comes back.
And stepping down only works while Patroni itself is running: for the case where it freezes, its documentation
recommends [a watchdog](https://patroni.github.io/latest/watchdog.html).

You can run the flood yourself with Docker and Python:
[postgres-two-site-failover](https://github.com/LuisEduardoGE/postgres-two-site-failover).

---

*Luis Eduardo G. Espindola: full-stack developer (Python and TypeScript) in Belgium.*\
*Code: [github.com/LuisEduardoGE/postgres-two-site-failover](https://github.com/LuisEduardoGE/postgres-two-site-failover)*\
*Elsewhere: [GitHub](https://github.com/LuisEduardoGE) · [LinkedIn](https://www.linkedin.com/in/luisgespindola/)*
