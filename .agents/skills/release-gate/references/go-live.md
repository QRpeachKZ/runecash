# Going live — first VPS deployment and rollback (RuneCash)

RuneCash is a personal, single-owner Local-First system. "Go-live" means the server stack in `server/deploy/` is running on the owner's VPS behind HTTPS, the mobile app is installed on the owner's phone(s) (Android/iOS target per Rune support), and the owner has accepted the security/backup posture. **Secrets, `.env`, Docker deployment on VPS, and production migrations are human-confirmed boundaries** (`AGENTS.md` § 6).

## First go-live, step by step

1. **Decide branches and deployment mechanism once.** Name product and deployment branches/tag scheme in `docs/release.md`. Define how VPS updates: e.g. fast-forward a `prod` branch/tag, then on VPS run approved pull + `docker compose` build/up from `server/deploy/` (clean checkout), with healthchecks. Treat pushes to the deploy branch as deploys.
2. **Whole-product independent review before first release.** Before the production branch/tag exists, review the whole history/product at HEAD plus working tree (every finding INTRODUCED), using a fresh clean session, preferably another model family, per `independent-review`. Fix High/Critical and introduced above Low until bar holds; run security/performance checks + dependency advisories + docs checks; record.
3. **VPS prerequisites, prepared by coordinator, executed by owner:**
   - DNS/hostname for TLS reverse-proxy (Caddy/Nginx per DESIGN.md § 8); ports 80/443 only public; `runecash_internal` network isolated; `runecash-api`/`runecash-db`/`runecash-mcp-*` not publicly exposed; MCP only internal/`127.0.0.1` or stdio `docker exec` per design.
   - Owner creates production `.env`/secrets on VPS outside Git: PostgreSQL credentials, `RUNECASH_MOBILE_TOKEN`, per-agent tokens with their `(origin, permissions)` registry entries, MCP instance configs (`origin` fail-fast, token, mode `read_only`/`read_write`). Generated secrets are generated now; never paste keys into chat/logs; rotate anything that touched chat. `.env.example` and `docs/variables.md` list every variable the code reads with placeholders/rotation/risk; prod secrets kept out of development checkout/agent environment.
   - **Token registry consistency:** each agent token maps to exactly the `origin` configured in the matching `runecash_mcp-*` instance; `read_only` instances register no write tools; verify with tests/checks before exposing. `origin` never a tool parameter.
   - TLS certificates/volume, reverse-proxy route allowlist **only** `/api/v1/health` and `/api/v1/sync/*` public; rate/body limits per design; reverse-proxy config reviewed.
   - Database named volume `runecash_pgdata`; backup schedule `pg_dump` rotation 14 daily + 4 weekly to host; owner knows where dumps live and access controls. First go-live: run a restore drill or at least verify a dump can be listed/restored into a scratch DB before relying on it (record date/evidence). Schedule recurring restore drill and record dates.
4. **Configure mobile connection:** HTTPS URL, mobile token, device id; offline remains default until server configured. Verify `offline_only` still works when server absent; verify sync bootstrap behavior on test data before using owner real data.
5. **Preconditions + go/no-go (`checklist.md § 1–2`).** Post checklist evidence; name all suites not run and visible phases not tried; owner gives explicit go in chat. First release no prior deploy tag; this is the first `prod` promotion/update.
6. **Promote/update from clean release checkout at `<cleared>`** (server first, then mobile if released): back up (first go-live fresh DB or existing empty), apply migrations with named production target/owner-approved procedure, start/update Compose, verify.
7. **Verify serving build beyond deploy log** (`checklist.md § 4`): `/api/v1/health` status/schema version/`server_time`; code-and-schema probe via API 404 path; prove new build serves via add/remove content probe or build identity; check every container (`reverse-proxy`, `runecash-api`, `runecash-db`, each `runecash-mcp-*`) current/healthy; verify hardening: public routes only health/sync, TLS, missing/wrong token refused, agent API/MCP/DB unreachable from internet, MCP `origin` fail-fast/read_only tools absent; backup evidence exists; run `just server-smoke <url>` last (write-free). For mobile: build id/version matches reviewed tag/commit; install on owner surfaces with exact steps; verify owner phone carries reviewed build.
8. **Tag and record** after checks (`<phase>-<date>`/version); update `PLAN.md`, `docs/decisions.md`, coverage map, release history/release log with evidence, commits/build identities, migration/backup results.

## What counts as "live"

- The reviewed commit/artifact serves on the VPS/mobile surface (proved beyond the deploy log) and all serving containers are healthy/current; smoke/post-deploy checks pass; owner gave go after preview. A push or successful `docker compose up` alone is not "live".
- Nothing unreleased is described in present tense in docs/agent responses. If a service/capability is not yet implemented (e.g. sync before M2), docs say future/not built, not implied by deployment.

## Secrets and environment hygiene

- Every environment variable: placeholder in `.env.example`, row in `docs/variables.md`, validation in env schema failing on missing/malformed (run at build and boot where applicable) — never print secret values; token comparison constant-time; `.env` gitignored and never in agent env for dev work. Production credentials live only in `.env`/secrets on VPS outside Git, loaded into the one command needing them.
- If a secret leaks into git/chat/log/artifact: rotate/revoke immediately (owner action), check history/artifacts, record incident/decision; do not just delete the line.
- Container hardening: non-root where practical, pinned base image tags/digests, minimal exposed ports, internal network, healthchecks, log rotation no secret printing, backups access-controlled.

## Rollback

Rolling back code, schema, a container/config or a key. Define the rollback procedure in `docs/release.md` before first go-live; rehearse mentally/where safe; never assume it.

- **App/container rollback:** redeploy previous reviewed image/commit from clean checkout/tag. Only safe once known to run against current schema (expand/contract migrations keep old code working). If schema changed incompatibly, app rollback alone is not safe; do forward fix or restore per decision below.
- **Schema rollback:** prefer forward corrective migration reviewed like any other change. Restoring a production dump loses data after backup; only with owner explicit decision accepting loss, verified backup/restore steps, and usually stopping writers. Record what data is lost. A production restore is a human-confirmed action.
- **Config/secret rollback/rotation:** previous config can be restored only with owner; key rotation revokes old token/changes registry; revoking an agent token or setting `read_only` takes effect without touching other agents/mobile (DESIGN.md § 8). Never restore a leaked secret.
- **Mobile rollback:** phone installs may not downgrade cleanly. Prefer forward fix; keep snapshot export/backup; if an update breaks, stop sync/prompt export, keep old local DB intact; never instruct data-destroying reinstall as first response.
- **Rollback is verified like a release:** after rollback run `just gate` on the rolled-back commit if code changed, independent review for the rollback change? At minimum, verify serving build/schema/health/smoke and that data integrity probes pass; record evidence and owner approval. A rollback that silently breaks schema/data is worse than outage; contain/stop writes (e.g. keep sync unavailable) before risky restore.

## Guards and hosted CI (when added as its own change)

- **A fail-closed guard/hosted CI is never added in the same change as the product it guards.** Wire it as its own reviewed change with tests (e.g. CI fails on missing required suite/migration/secret; route/allowlist check; env schema).
- Hosted CI, if added, runs `just gate` minus checks requiring local Docker/headless Rune/sync (record what it leaves out and why) and never replaces local gate. GitHub/remote branch protection optional; owner decides. CI secrets never echo; don't run production-deploy from CI without explicit owner-approved mechanism; deploy remains human-gated.
- If CI status/tooling is unavailable, record local gate evidence in release/output as usual; never claim CI passed without reading it.

## Backup and restore drills

- DESIGN.md § 8: regular automatic `pg_dump` with rotation (14 daily + 4 weekly) plus full copy in local SQLite on phone. Keep dates of backup checks/restore drills in release/environment record.
- A stale/missing drill is a warning named in go message, not hidden; a suspected missing backup is a blocker for destructive migration. Record what was tested (dump file timestamp/size, restore into scratch DB, row counts/known account), who ran it, date.
- Backups on host must not be publicly readable or committed; access restricted; retention follows plan; losing phone+backup loses history. Mobile snapshot export/import is a complementary manual backup path; its round-trip tested.
