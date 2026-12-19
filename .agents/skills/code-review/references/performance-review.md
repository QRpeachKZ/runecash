# Sub-case: performance review

A specialisation of the parent engine. The anchor changes; the refutation discipline and the report contract do not.

**Anchor:** workload → resource demand → growth or contention → material consequence.

The agreement being tested is between what the code *assumes about its workload* and what the workload *will actually be*. Code written against seed data agrees with a world that will not exist in real use. That is the same shape as any other broken agreement: two participants, each reasonable alone.

## The universal core

Language- and stack-agnostic. Apply before any technology-specific checklist.

- **Repeated work** — scans, parsing, serialisation, allocation, initialisation or I/O performed again where a single pass, a hoist or a reuse would do.
- **Growth relationships** — how does resource use scale with input size, with concurrency, and with elapsed time? Superlinear growth in any of the three is the finding; the constant factor is not.
- **Retention** — queues, buffers, caches and collections that grow without a bound, an eviction policy or backpressure. Unbounded retention is a failure with a delay on it.
- **Copying and conversion** — data copied or converted between representations on a hot path, especially at a boundary where both sides could have agreed on one representation.
- **Serialisation and contention** — lock duration and scope, single-threaded chokepoints, head-of-line blocking, and work held inside a critical section that did not need to be.
- **Amplification** — retries, polling, fan-out and cache misses that multiply one logical request into many real ones. Check the multiplier under failure, not under success.

## RuneCash-specific places to check

- **Reports/analytics must be computed in SQL** (SQLite on mobile, PostgreSQL on server), not by loading all rows into app/LLM memory and aggregating. Check indexes for date/category/account/tag/origin filters; avoid N+1 queries for parent/child categories or per-account balances; paginate large transaction lists and sync pulls.
- **Sync batches:** push max 500 entities, pull paged by `server_seq`; apply batch in one transaction without per-row round trips/commits; avoid O(n²) entity lookup/conflict checks; ensure cursor index on `server_seq`, outbox indexes, entity ids.
- **SQLite WAL on mobile:** synchronous/commit behavior, transaction scope for write+outbox, report queries not blocking UI thread, bounded memory for large history and snapshot import/export (streaming where needed).
- **Snapshot/migration utility (`mk_to_runecash`):** exact decimal arithmetic can be slow if naive; avoid quadratic xlsx parsing; stream rows; memory bound for large files; category mapping lookups indexed.
- **MCP/API:** tool limits (list_transactions max 100), query parameters indexed, token lookup should not scan unbounded config per call, avoid extra network hop loops; Docker Compose resource/healthcheck behavior not pathological.
- **Mobile UI (Rune headless scenarios):** Quick Add path should not run synchronous heavy queries/reports on every keystroke; feed rendering should page/virtualize or bound rows; measure scenario frame timing rather than trust impressions. Never trade correctness/offline invariants for a benchmark.

## What makes a performance finding

All three, or it is not a finding:

1. **A reachable workload** — the input size, rate or concurrency is one the system will actually meet, established from code/context rather than assumed (e.g. realistic personal finance history size vs sync batch cap 500).
2. **A resource cost or growth relationship** — what is consumed, and how it scales.
3. **A material consequence** — latency a user feels (e.g. Quick Add >5s target, UI freeze), a resource limit hit (memory/disk/battery), or a failure that results.

## Refutation

Refute against real bounds, amortisation, reuse, actual call frequency, and deliberate trade-offs. A nested loop over a collection with a hard bound of four is not a finding. A missing cache in code called once at startup is not a finding. A query on a personal dataset may be fast enough for realistic bounds — measure or bound it before reporting.

**Distinguish measurement from static deduction, and label which you did.** Never invent a timing. Never report absent caching, a nested loop or a missing index as a finding on its own — without a workload, those are observations, not defects.
