# RuneCash Frozen Contract — Sync Protocol v1 (State-based Push/Pull)

**Status:** Frozen (M0) · **Protocol Version:** `1` · **Applies to:** `mobile/crates/runecash-sync`, `mobile/crates/runecash-store`, `server/runecash_api`, `server/deploy/reverse-proxy`.

---

## 1. Transport, Endpoints & Authentication

All sync routes live under `/api/v1` and are the **only** endpoints exposed publicly through `reverse-proxy` (TLS 1.3):

| Method & Path | Auth | Purpose |
|---|---|---|
| `GET /api/v1/health` | Public (unauthenticated) | Liveness, DB schema version, protocol version, and `server_time` |
| `POST /api/v1/sync/push` | `Authorization: Bearer <RUNECASH_MOBILE_TOKEN>` + `X-Device-Id` | Push local outbox entities (up to 500 per batch) |
| `GET /api/v1/sync/pull` | `Authorization: Bearer <RUNECASH_MOBILE_TOKEN>` + `X-Device-Id` | Pull server changes with `server_seq > since_seq` |

### Required Headers (Push & Pull)
- `Authorization: Bearer <token>` — MUST match `RUNECASH_MOBILE_TOKEN` via constant-time comparison. Missing/invalid token returns `401 Unauthorized`. Agent tokens (`scope = "agent"`) are NOT accepted on sync routes (`403 Forbidden`).
- `X-Device-Id: <device_id>` — Required non-empty identifier (`^[a-zA-Z0-9._-]{1,64}$`). Recorded in `AuditLog.actor` as `mobile:<device_id>`. Missing or invalid header returns `400 Bad Request` (`invalid_device_id`).
- `Content-Type: application/json` for `POST /api/v1/sync/push`.

---

## 2. Endpoint Schemas

### 2.1 `GET /api/v1/health`

Response `200 OK`:
```json
{
  "status": "ok",
  "protocol_version": 1,
  "schema_version": "0001_initial",
  "server_time": "2026-12-19T12:00:00.000Z"
}
```

### 2.2 `POST /api/v1/sync/push`

**Batch size cap:** Maximum **500 items** per request (`len(items) <= 500`). An empty `items` array is valid (`200 OK`, empty `results`). Exceeding 500 items returns `400 Bad Request` (`batch_limit_exceeded`).

Request body:
```json
{
  "protocol_version": 1,
  "items": [
    {
      "entity_type": "account",
      "entity": {
        "id": "019b3500-0000-7000-8000-000000000001",
        "name": "Cards RUB",
        "currency": "RUB",
        "opening_balance_minor": 100000,
        "opening_balance_at": "2026-12-01T00:00:00.000Z",
        "archived_at": null,
        "updated_at": "2026-12-19T10:00:00.000Z",
        "deleted_at": null
      }
    }
  ]
}
```

`entity_type` MUST be `"account" | "category" | "transaction"`. Each `entity` carries its **full current state** matching `contracts/domain-rules.md`.

Response `200 OK`:
```json
{
  "protocol_version": 1,
  "server_time": "2026-12-19T12:00:00.250Z",
  "results": [
    {
      "entity_type": "account",
      "entity_id": "019b3500-0000-7000-8000-000000000001",
      "status": "applied",
      "server_seq": 42,
      "reason_code": null,
      "message": null
    }
  ]
}
```

#### Per-item Result Statuses

| `status` | Meaning | `server_seq` | `audit_log` Action |
|---|---|---|---|
| `applied` | Inserted new entity, or client state won LWW over older server state | Assigned monotonic `server_seq` | `create`, `update`, or `delete` (plus `conflict_superseded` if an existing differing server version was overwritten) |
| `noop` | Server already stores an identical canonical state for `(entity_type, entity_id)` | Existing `server_seq` (no increment) | None |
| `superseded` | Server stores a newer version (or equal `updated_at` with differing fields under tie-breaker) | Existing server `server_seq` (no increment) | `conflict_superseded` (full losing client entity saved in `before`, winning server entity in `after`) |
| `rejected` | Entity violates domain rules, immutability, or foreign keys | `null` | None |

`reason_code` is non-null when `status == "rejected"` (using codes from `contracts/domain-rules.md` § 5) or optionally `"server_newer"` / `"equal_timestamp_server_wins"` when `status == "superseded"`.

### 2.3 `GET /api/v1/sync/pull`

Query parameters:
- `since_seq`: non-negative integer cursor (default `0`). Returns entities with `server_seq > since_seq`.
- `limit`: integer `1..=500` (default `500`). Values `< 1` or `> 500` return `400 Bad Request` (`invalid_limit`).

Response `200 OK`:
```json
{
  "protocol_version": 1,
  "server_time": "2026-12-19T12:00:01.000Z",
  "since_seq": 0,
  "next_seq": 45,
  "has_more": false,
  "changes": [
    {
      "server_seq": 42,
      "entity_type": "account",
      "entity": { "...": "..." }
    }
  ]
}
```

- `changes` are ordered by `server_seq ASC`.
- When `changes` is empty, `next_seq == since_seq` and `has_more == false`.
- When more changes exist beyond `limit`, `has_more == true` and the client issues another `Pull` with `since_seq = next_seq`.

### 2.4 Error Response Envelope

For non-2xx responses (`400`, `401`, `403`, `413`, `422`, `429`, `500`):
```json
{
  "error": {
    "code": "batch_limit_exceeded",
    "message": "Push batch cannot exceed 500 items",
    "details": { "max_items": 500, "received": 501 }
  }
}
```

---

## 3. Topological Apply Order

Both the server (on `Push`) and the client (on `Pull`) MUST apply items in strict topological order inside a single database transaction so offline-created dependency graphs never fail foreign key checks:

1. `accounts`
2. root `categories` (`parent_id == null`)
3. child `categories` (`parent_id != null`)
4. `transactions`

Within each tier, preserve incoming order (server `Push`) or `server_seq ASC` (client `Pull`).

On server `Push`, each item runs inside a savepoint (`SAVEPOINT`) within the batch transaction:
- If an item is `rejected`, only that item's savepoint rolls back; valid independent items in the same batch still commit.
- If a parent entity (e.g., an account) was `rejected`, dependent items in later tiers referencing it also fail with `status: "rejected"`, `reason_code: "foreign_key_missing"`.
- Response `results` preserves the original request item order (or returns one entry per pushed item keyed by `(entity_type, entity_id)`).

---

## 4. Last-Write-Wins (LWW) Conflict Resolution & Audit Preservation

Comparison uses UTC RFC 3339 ms `updated_at` between the incoming entity `I` and stored entity `S`:

1. **No existing row `S`:** Validate `I` → insert, bump `server_seq`, log `create` (or `delete` if `I.deleted_at != null`), return `applied`.
2. **Canonical equality (`canonical(I) == canonical(S)`):**
   - Check immutable fields first (e.g., `Transaction.origin` — already equal if canonical states match).
   - Return `noop`. Do NOT bump `server_seq`. Do NOT write `audit_log`.
3. **Immutable field violation:** If `entity_type == "transaction"` and `I.origin != S.origin`, return `rejected` (`reason_code = "origin_immutable"`), regardless of `updated_at`.
4. **`I.updated_at > S.updated_at` (Client wins):**
   - Validate `I`. If invalid → `rejected`.
   - Record `audit_log` with `action = "conflict_superseded"`, `actor = "mobile:<device_id>"`, `before = S` (full losing server version), `after = I` (full winning client version), `metadata = { "winner": "client" }`.
   - Update row `S -> I`, bump `server_seq`, return `applied`.
5. **`I.updated_at < S.updated_at` (Server wins):**
   - Record `audit_log` with `action = "conflict_superseded"`, `actor = "mobile:<device_id>"`, `before = I` (full losing client version), `after = S` (full winning server version), `metadata = { "winner": "server", "reason": "server_newer" }`.
   - Keep `S` untouched (do NOT bump `server_seq`), return `superseded` (`reason_code = "server_newer"`).
6. **`I.updated_at == S.updated_at` and `canonical(I) != canonical(S)` (Deterministic Tie-Breaker):**
   - **Server wins deterministically.**
   - Record `audit_log` with `action = "conflict_superseded"`, `actor = "mobile:<device_id>"`, `before = I` (full losing client version), `after = S` (full winning server version), `metadata = { "winner": "server", "tie_breaker": "server_wins_on_equal_updated_at" }`.
   - Keep `S` untouched, return `superseded` (`reason_code = "equal_timestamp_server_wins"`).

**Client Pull LWW rule:** When applying a pulled entity `P` over local row `L`:
- If `L` does not exist → insert `P`.
- If `P.updated_at >= L.updated_at` → overwrite `L` with `P` (consistent with server-wins on tie).
- If `P.updated_at < L.updated_at` AND `L` is still dirty in `sync_outbox` → keep `L` so the next Push uploads the newer local edit.

---

## 5. Client Outbox Removal Rule

Each local write (create, update, soft delete) atomically writes the entity AND upserts a row in `sync_outbox(entity_type, entity_id, queued_updated_at, local_rev)` within the **same SQLite transaction**.

Before sending a Push batch:
1. Client reads up to 500 outbox entries along with their `local_rev` (and current entity state).
2. Client sends `POST /api/v1/sync/push` without holding a write lock during network I/O.
3. Upon receiving `200 OK`, inside a SQLite transaction, for each result:
   - If `status` is `applied`, `noop`, or `superseded`: delete from `sync_outbox` **ONLY WHERE `entity_type = ? AND entity_id = ? AND local_rev = ?`** (i.e., if the user edited the entity again while the Push HTTP request was in flight, `local_rev` has incremented, so the outbox entry MUST NOT be removed and will be pushed in the next cycle).
   - If `status` is `rejected`: do NOT silently discard; record `last_error_code` / `rejected` marker so the user/diagnostics can surface it without blocking subsequent valid items.

---

## 6. Clock Skew Detection

- Every `/api/v1/health`, `/api/v1/sync/push`, and `/api/v1/sync/pull` response includes `server_time` (UTC RFC 3339 ms).
- Client computes `skew_ms = |client_utc_now_ms - parse(server_time)|`.
- Threshold: **60,000 ms (60 seconds)**.
  - If `skew_ms > 60_000`: client sets `clock_skew_warning = true` and displays a warning banner in Settings/Sync UI (sync still completes; warning clears once `skew_ms <= 60_000`).
  - Boundary: `skew_ms == 60_000` does NOT trigger the warning (`> 60_000` strictly).

---

## 7. Offline Bootstrap Semantics

When a mobile client that operated in `offline_only` mode connects to a VPS for the first time:
1. Ensure all local entities (`accounts`, `categories`, `transactions`, including tombstones) are queued in `sync_outbox`.
2. Execute `Push` in batches of ≤ 500 until `sync_outbox` is drained.
   - If both phone and server were seeded from the same `runecash_snapshot.json`, identical `UUIDv7` entities return `noop` — zero duplicates are created.
   - If either side edited a shared entity offline, LWW resolves it cleanly and logs `conflict_superseded`.
3. Execute `Pull(since_seq = 0, limit = 500)` in a loop until `has_more == false`, advancing `last_synced_seq = next_seq` atomically after each page commits.

---

## 8. Additive Compatibility Rules (Old Client ↔ New Server)

Within `protocol_version = 1`:
1. **Servers MAY add** new optional fields to response objects (`health`, `push`, `pull`, entity payloads) and new optional fields (with sensible defaults) to request payloads.
2. **Clients MUST ignore** unknown JSON fields when deserializing server responses.
3. **Servers MUST NOT** rename, remove, or change the type/semantics of any v1 field, nor send a new enum variant that v1 clients cannot parse unless gated behind a new `protocol_version >= 2`.
4. Breaking changes require bumping `protocol_version` and negotiating via endpoint or version field.
