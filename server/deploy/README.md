# RuneCash Self-Hosted Deployment (`server/deploy`)

This stack runs the complete RuneCash server on a single VPS using Docker Compose:

- **`reverse-proxy` (Caddy):** Public HTTPS (`80`/`443`) exposing **only** `/api/v1/health`, `/api/v1/sync/push`, and `/api/v1/sync/pull`. All agent routes (`/api/v1/accounts`, `/api/v1/transactions`, `/api/v1/analytics/*`, `/api/v1/whoami`, etc.) are rejected with `403`.
- **`runecash-api` (FastAPI):** Internal-only REST API, Sync Engine, Token Registry, SQL Analytics, and automatic Alembic migrations on startup.
- **`runecash-db` (PostgreSQL 16):** Internal-only database with `runecash_pgdata` volume and DB-level domain constraints & triggers.
- **`runecash-mcp-hermes` (MCP Server):** Universal parameterized `runecash_mcp` bound strictly to `127.0.0.1:8090` (Streamable HTTP) and also usable via `docker exec` (`stdio`).

## 1. Initial Setup on VPS

```bash
cd server/deploy
cp .env.example .env
chmod 600 .env
# Edit .env with your domain and strong random tokens (`openssl rand -hex 32`)
docker compose up -d --build
```

Verify health:
```bash
curl -fsS https://<your-domain>/api/v1/health
curl -fsS http://127.0.0.1:8090/health
```

## 2. Connecting Agents (Hermes & Additional Agents)

### Streamable HTTP (localhost on VPS)
Point your MCP client at:
```text
http://127.0.0.1:8090/mcp
```
Send the instance's client bearer token on every Streamable HTTP request:
```text
Authorization: Bearer <RUNECASH_MCP_HERMES_AUTH_TOKEN>
```
`RUNECASH_MCP_AUTH_TOKEN` (set via `RUNECASH_MCP_HERMES_AUTH_TOKEN` in `.env`) is **required** for Streamable HTTP transport: the container fails fast on startup if it is unset or empty, and rejects missing or invalid tokens with `401 Unauthorized` (the `/health` endpoint remains reachable on loopback for Docker healthchecks). Keep the port published strictly on `127.0.0.1`.

### Stdio via `docker exec` (unaffected by `RUNECASH_MCP_AUTH_TOKEN`)
```bash
docker exec -i <compose-project>-runecash-mcp-hermes-1 \
  python -m runecash_mcp --transport stdio
```

### Adding Another Agent (`read_only` or `read_write`)
1. Add a new token entry to `RUNECASH_AGENT_TOKENS_JSON` in `.env`:
   ```json
   {"<token>":{"origin":"agent:analyst","permissions":"read_only"}}
   ```
2. Add a service block copying `runecash-mcp-hermes` with `RUNECASH_MCP_ORIGIN=agent:analyst`, `RUNECASH_MCP_PERMISSIONS=read_only`, and a dedicated `127.0.0.1:<port>:8090` mapping.
3. Restart Compose (`docker compose up -d`). If `origin` or `permissions` disagrees with the token registry, the MCP container fails fast on startup.

## 3. Local CLI Snapshot Import / Export

Snapshot import/export is strictly CLI-only inside `runecash-api` (never exposed over HTTP):

```bash
# Export deterministic runecash_snapshot.json
docker compose exec -T runecash-api \
  python -m runecash_api.cli snapshot export --output - > runecash_snapshot.json

# Atomic strict import (e.g. from mk_to_runecash or mobile backup)
docker compose exec -T runecash-api \
  python -m runecash_api.cli snapshot import --input - < runecash_snapshot.json
```

## 4. Rotating Backups (14 Daily + 4 Weekly)

Schedule `backup.sh` via cron (e.g., daily at 03:15 UTC):
```cron
15 3 * * * BACKUP_DIR=/var/backups/runecash /path/to/runecash/server/deploy/backup.sh
```
