# Correctness taxonomy — thirteen lenses, with detection tells

*Reference for the correctness sub-case — the core of the `code-review` skill. The performance and security sub-cases have their own files alongside this one.*

Overlapping diagnostic lenses, not a classification scheme and not a quota. Each entry says **how you detect it**, because a class name alone changes nothing about what a reviewer looks at.

Lenses 1 and 2 are the ones strong reviewers — human and machine — miss most often, and the only two that warrant an explicit forced probe rather than a read-through. Both are failures of *looking*, not of judgement: the code reads sensibly at each participant, and the defect exists only in the relationship between them.

---

### 1. Authority reconciliation
Follow a proposed value through validation, normalisation, negotiation or commit. Identify downstream state still derived from the **proposal** when the authority can legitimately return something different. Check that reconciliation happens *before* the first consequential use.

> **A requested value is not an applied value.** Anywhere a system can say "I heard you, and here is what I actually did", the reply is the authority — and the request is not.

**Probe:** construct an execution where the effective answer differs from the requested one, then ask which stored state, which UI, which later call and which log line still carry the request.

*RuneCash examples:* client sends `origin` in JSON but server derives it from token; mobile sends `updated_at` but server LWW picks another version; requested category parent rejected/constrained by DB; sync push status `applied` vs `noop`/`superseded`/`rejected`; MCP instance `origin` config vs token registry entry.

### 2. Identity and correlation
Trace how an operation's result finds its originating entity. Establish the correlation key's **uniqueness, stability and lifetime** under overlapping operations, reordering, removal and reuse. A label, an index, a position or arrival order is suspicious exactly when one of those can fail.

**Probe:** run two operations concurrently and complete them out of order. Then remove one mid-flight and reuse its slot.

*RuneCash examples:* UUIDv7 idempotency key reuse across retried `add_transaction`/sync push; `transfer_group_id` linking out/in legs across currencies/accounts; `sync_outbox` item referencing entity after rename/soft-delete; `server_seq` cursor paging while new writes arrive; `actor` vs `origin` in audit rows.

### 3. Freshness and generations
Mark every value captured before a yield, await, callback, timer or lock release. Determine what can change before it is used, and whether the operation still targets the intended entity *and version*. Check what the code actually does with a stale result — ignore, apply, or apply silently.

*RuneCash examples:* local edit while sync push in flight (must not clear outbox entry re-modified); report query reading accounts/categories changed during batch; cached app store state after external pull; clock skew calculation using stale server_time.

### 4. Lifecycle and derived state
Compare every reachable construction, replacement, restoration, reset, failure and termination path. Look for derived fields or cached decisions correctly re-established on one path and wrongly retained on another. Two paths that should end in equivalent state are an agreement like any other.

*RuneCash examples:* account archived vs deleted; category parent changed while subcategories active; transaction soft-deleted then re-pushed/re-pulled; draft→confirmed status transition affecting balance; token revoked/read_only switched at runtime; snapshot import replacing local state/outbox.

### 5. Atomicity and partial failure
Split multi-effect operations at each failure and cancellation point. Is partial state permitted, recoverable and accurately reported? Look for success reported before the required effects are durable.

*RuneCash examples:* local create + outbox insert in one SQLite transaction; transfer creates two legs atomically or neither; server push batch topological transaction and per-entity results; `audit_log` + mutation + `server_seq` increment atomic; sync client applying pull pages + cursor update.

### 6. Replay and effect cardinality
Follow retries, duplicate delivery, repeated callbacks and re-entry into effects. Compare the actual delivery guarantee against the required effect count — especially where an effect costs money, sends a message or mutates a shared total. Inspect deduplication scope, lifetime, and behaviour after partial success.

*RuneCash examples:* `Transaction.id`/`idempotency_key` replay creates one row; sync push retry after lost reply returns `noop`/applied without duplicate; outbox not cleared on failed/rejected push; repeated pull since same cursor idempotent; snapshot import duplicate UUIDv7 collapsed; cron summary jobs re-run safe.

### 7. Composition and precedence
Trace independently produced pieces through merge, reduction, ordering and dispatch. Compare the real overwrite and selection rules against the intended authority or priority — including transformations applied *after* the merge that quietly re-order or re-key it.

*RuneCash examples:* LWW by `updated_at` UTC ms with equal timestamps tie-break; push topological order accounts → root categories → child categories → transactions; report joins category parent/child and transaction tags/origin filters; config precedence for MCP origin/token; reverse-proxy route allowlist order.

### 8. Bounds, units and accounting
Follow counts, lengths, offsets, capacities and totals through every transformation. Check empty and boundary cases, overflow, rounding, and whether measurement and consumption use the same unit and representation.

*RuneCash examples:* integer minor units conversion (no floats; exact decimal in migration), `amount_minor > 0`; currency precision per ISO-4217; batch limit 500; pull pagination; date boundary UTC vs local day; `amount_minor` overflow bounds; report period inclusivity; sign of expense/income/transfer in balance formula.

### 9. Framing and incremental processing
Compare logical item boundaries against actual read, write, iterator and callback boundaries. Test split items, combined items, partial writes and early termination. Inspect buffering, flush and finalisation — especially the last item.

*RuneCash examples:* JSON snapshot streaming/parsing; pull pages by `server_seq` with equal values across pages (tie-break by id?); push batch chunking at 500; SQLite outbox batching; CSV/xlsx migration row reading including footer/blank row; streaming export final flush.

### 10. Representation and information loss
Compare the values a producer can emit against the distinctions a consumer relies on. Trace round-trips and derived outputs for distinctions that disappear. **This is the highest-frequency class in every corpus examined** — planted and natural — so give it more than one pass.

Three sub-shapes carry most of it:

- **The nullish family.** *Pending*, *absent*, *empty*, *zero*, *false* and *failed* are six different states that collapse into each other with alarming ease. A failed read returning an empty result, a never-started resource reported as broken, a guard that excludes `null` but not `undefined`, an explicit null skipped as though the field were missing, a string `"false"` landing in a boolean, a sentinel like `-1` standing in for "no answer" and then being counted. *RuneCash examples:* `parent_id` null root vs missing vs deleted parent; `category_id` null for transfers/unlabeled draft; `transfer_group_id` null; `deleted_at` null vs empty string; `draft` vs `confirmed`; origin empty vs missing; optional tag list vs null; synced cursor 0 vs unset. **Probe:** for each value that can be missing, enumerate which of the six it can actually be, and check the consumer distinguishes the ones that matter.
- **Projection and field-set drift.** A producer — a query, a DTO, a serializer, a mapper — stops emitting a field, and consumers degrade silently rather than failing. *RuneCash examples:* snapshot JSON schema vs mobile/server importer; API DTO vs MCP tool output vs mobile sync entity; `audit_log` before/after snapshots; report rows missing currency/parent id. **Probe:** diff the field set a producer actually selects/emits against every field its consumers read, including nested projections and fields a renderer touches. Check for a field read under a name the producer never emits.
- **Unresolved values stored as resolved ones.** A promise, a future, a lazy handle or a still-loading state persisted or compared as though it were the settled value. *RuneCash examples:* in-flight sync result applied as final; pending draft status treated as confirmed; async migration/import result recorded before completion. **Probe:** anywhere a value has a "not ready yet" state, find who reads it without checking.

Then the ordinary axes: signed versus unsigned, canonical forms, precision, encoding, equality semantics, timezone normalization, Unicode (emoji in notes/tags), SQLite/PostgreSQL type affinity differences.

**Tell:** a cast, an `any`, a non-null assertion or a suppressed warning at a boundary is where contracts go to die — the annotation exists precisely because the two sides disagreed and someone silenced the compiler rather than reconciling them. Treat every one of them on a boundary as a candidate.

### 11. Ownership, completion and progress
Trace who may mutate, release, cancel and complete an operation or resource. Inspect exceptional exits and competing terminal paths for premature release, missing completion, deadlock, or use after ownership changed hands.

*RuneCash examples:* SQLite transaction/lock ownership in store; sync outbox entry ownership during concurrent local edits; sync job/worker cancellation; storage handle lifecycle; Hermes cron job overlapping runs.

### 12. Decisions and dispatch
Enumerate the meaningful states and inputs for consequential predicates and dispatch tables. Compare branches against supported expectations: overlapping conditions, inverted tests, missing cases, and what the fallback actually does. Check the *default* a framework or language supplies when the code specifies nothing — an unstated default is still a decision.

**Include reachability, not just correctness.** Ask of each consequential branch whether any input can reach it, and of each scheduled/registered thing whether anything actually starts it. A predicate that can never be true, a handler never wired up, a writer whose output can never reach disk, and a job whose scheduler is never started are all defects that read as perfectly correct code. *RuneCash examples:* MCP `read_only` method registration; tool listed in schema but not handled; reverse-proxy route configured but upstream wrong; cron entry never scheduled; migration file not included in runner; report filter branch for `origin` prefix.

### 13. Verification and observability
Follow what happens when each step *fails*, and ask what would make the failure visible. Look for checks that cannot fail, oracles that measure something other than the thing they claim to, exceptions swallowed into a success path, gates that skip their subject, and effects whose absence nothing would detect. A step that always passes is not a passing step.

**Probe:** for each guarantee the system claims, name the observation that would break if it stopped holding. If there is none, the guarantee is decorative. *RuneCash examples:* audit log write failure swallowed; sync returns success while outbox not cleared/partial; health endpoint reporting ok without DB/schema check; tests with fallback path passing when feature absent; MCP `origin` validation error caught and defaulted.

---

## Using these

- They overlap on purpose. One defect can be lens 1 and lens 3 at once; report the root cause once.
- Absence of findings under a lens is a valid result. Do not manufacture one to fill the table.
- Finding nothing under lenses 1 and 2 is worth a second look *only* if you never constructed their probes — a read-through reliably returns nothing here, which is exactly the failure mode.
- None of these is language- or framework-specific. If a lens seems inapplicable, say which property of the system makes it so.
