# Sub-case: security review

A specialisation of the parent engine. The anchor changes, and one refutation rule is **inverted** relative to correctness — read that section before running this sub-case alongside another.

**Anchor:** source → trust boundary → sink, with an attacker who controls the source.

The agreement being tested is between what a component *trusts* and what an attacker can *supply*. Where correctness asks "can this happen", security asks "can someone make this happen on purpose" — and an adversary will construct the unlikely execution deliberately.

## The universal core

Applies to a mobile client, API, MCP server, CLI, library, container — anything, with or without an HTTP handler.

- **Trust boundaries** — every point where data crosses from a less-trusted origin into a more-trusted context: arguments, environment, config files, stdin, filenames, archive members, network responses, deserialised state, MCP tool parameters, model output, snapshot JSON files, sync payloads, reverse-proxy forwarded requests.
- **Sinks** — where a value becomes an instruction rather than data: process execution, dynamic evaluation, SQL query construction, path resolution, template rendering, deserialisation, outbound requests, permission/origin/token writes, logging.
- **Injection by representation confusion** — a value interpreted in the syntax of the sink rather than as an opaque datum. Encode for the *sink*, not at the input. This is correctness lens 10 with an adversary steering it: SQL parameterization, shell-free subprocess args, path traversal in snapshot/export files, JSON schema strictness, header injection.
- **Validator/consumer differentials** — the check and the use disagree about what the value means: unanchored patterns, prefix allowlists (e.g. `origin` `agent:` prefix rules), normalisation applied on one side only, validation on one representation and execution on another, case/encoding differences in tokens/origin.
- **Fail-open paths** — error, timeout, cancellation, cache-miss and boundary branches that default to *allow*. Correctness lens 12 finds these; security decides what they cost. Examples: MCP origin validation defaulting, unknown token treated as read_write, reverse-proxy route fallback proxying everything, `read_only` check only in UI.
- **Secrets and sensitive data in transit to the wrong place** — logs, traces, error bodies, temporary files, crash dumps, `.env` accidentally committed/served, tokens in URLs/logs, snapshot including secrets, Docker compose defaults, anything an unprivileged local user can read. Token comparison should be constant-time; secrets outside Git.
- **Privilege and identity** — which principal an operation runs as, whether the check and the action name the same object, and what happens when they do not. RuneCash: token registry binding `(origin, permissions)`; `Transaction.origin` immutable; `AuditLog.actor` accuracy; MCP instance `origin` fail-fast and not a tool argument; `read_only` tools not even registered; container network isolation only internal DB/MCP + reverse-proxy exposing only health/sync; TLS/rate limit/body size on reverse-proxy; agent confirmation for risky deletes/mass changes.

## RuneCash trust-boundary map (verify against code/docs)

- **Internet → reverse-proxy (TLS) → `runecash-api`**: only `/api/v1/health` and `/api/v1/sync/*` public; sync requires `RUNECASH_MOBILE_TOKEN` + `X-Device-Id`; agent endpoints not public. Check route allowlist, TLS config, rate/body limits, forward headers not trusted blindly, auth fail-closed.
- **Phone ↔ sync API**: bearer token + `X-Device-Id`; sync payloads untrusted input — validate domain invariants, origin not client-settable for agent scope, size limits, no trusting client `server_seq`/timestamps blindly (LWW still safe but audit/conflict correctness).
- **Agent/Hermes ↔ `runecash-mcp-*` (127.0.0.1/stdio) ↔ `runecash-api`**: `origin` fixed by instance config (fail-fast), token bound in API registry; `origin` never a tool parameter; `read_only` has no write tools; `read_write` still cannot bypass validation/audit/confirmation; MCP not publicly exposed.
- **`runecash-api` ↔ PostgreSQL**: only API writes; migrations explicit; containers on internal network; DB credentials from `.env`; no agent direct DB access; SQL aggregation uses parameters.
- **CLI snapshot inside container ↔ DB**: local container access is operator boundary; snapshot input untrusted JSON validate schema/invariants; export has no secrets; not exposed over HTTP.
- **Mobile local store**: snapshot import/export files untrusted; SQLite injection via query construction; token storage for VPS sync (no leak to logs); app offline works without weakening auth for sync.
- **VPS operational surface:** secrets/tokens outside Git, constant-time compare, backups protected, containers isolated, no debug endpoints leaking config/tokens, dependency audit reachability.

## The inverted refutation rule

Under correctness, a defect that harms only the person who triggered it is still a defect. Under security it usually is **not** a finding: if the only victim is the attacker, on their own machine/account/data, and no shared system or privilege boundary is crossed, drop it.

The carve-outs where that refutation is **forbidden** include outbound-network sinks, shared quota/resource limits, data exposure, cross-principal/cross-origin flows (agent spoofing another agent or origin), server-side execution/rendering, secrets exposure, and multi-user/VPS shared infrastructure. Use the trust-boundary map above; do not reinvent one.

**Do not let the two rules leak into each other.** Running both dimensions in one review, keep the tests separate per finding: a defect dropped as a security finding may still be a correctness finding with a real consequence, and should be reported as one.

## What makes a security finding

The parent skill's five requirements, with the trigger read adversarially:

1. A supported obligation — the trust assumption, and what establishes it (e.g. `DESIGN.md` § 8–9, contracts, token registry intent).
2. A feasible execution — **including who the attacker is and what they control** (unauthenticated internet, a phone with a stolen/revoked token? another connected agent? a local file input?). Be concrete; don't assume network access the topology forbids.
3. A concrete contradiction — the boundary that fails to hold.
4. An observable consequence — **naming the victim**, who must not be only the attacker. Examples: an agent writes/reads data beyond its token permission/origin; `read_only` agent mutates; attacker alters financial records or audit; secret leaks to logs/response; public internet reaches agent API/MCP; production DB loss.
5. An examined counterargument — a real check at the sink, an unreachable path (container network, no public port), an upstream validator, or a non-dangerous sink. Cross-check `DESIGN.md` topology; e.g. the DB port isn't published, tokens from `.env` outside Git.

Findings are code-review results, not confirmed exploits. Say so. Cite both the attacker-controlled source and the sink/check that fails, with file and line.
