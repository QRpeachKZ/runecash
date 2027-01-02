#!/usr/bin/env bash
# Rotating PostgreSQL backup for RuneCash (14 daily + 4 weekly compressed pg_dump archives)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export COMPOSE_FILE="${COMPOSE_FILE:-${SCRIPT_DIR}/docker-compose.yml}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/runecash}"
POSTGRES_USER="${POSTGRES_USER:-runecash}"
POSTGRES_DB="${POSTGRES_DB:-runecash}"
DAILY_KEEP="${DAILY_KEEP:-14}"
WEEKLY_KEEP="${WEEKLY_KEEP:-4}"

DAILY_DIR="${BACKUP_DIR}/daily"
WEEKLY_DIR="${BACKUP_DIR}/weekly"
mkdir -p "${DAILY_DIR}" "${WEEKLY_DIR}"
chmod 700 "${BACKUP_DIR}" "${DAILY_DIR}" "${WEEKLY_DIR}"

STAMP="$(date -u +%Y-%m-%dT%H%M%SZ)"
DAY_OF_WEEK="$(date -u +%u)" # 7 = Sunday
DAILY_FILE="${DAILY_DIR}/runecash-${STAMP}.sql.gz"
TMP_FILE="${DAILY_FILE}.tmp"

cleanup_tmp() {
  rm -f "${TMP_FILE}"
}
trap cleanup_tmp EXIT

docker compose exec -T runecash-db \
  pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --no-owner --no-acl \
  | gzip -9 > "${TMP_FILE}"

chmod 600 "${TMP_FILE}"
mv "${TMP_FILE}" "${DAILY_FILE}"

if [ "${DAY_OF_WEEK}" = "7" ]; then
  WEEKLY_FILE="${WEEKLY_DIR}/runecash-weekly-${STAMP}.sql.gz"
  cp -p "${DAILY_FILE}" "${WEEKLY_FILE}"
fi

# Rotate daily backups (keep newest DAILY_KEEP)
find "${DAILY_DIR}" -maxdepth 1 -type f -name 'runecash-*.sql.gz' \
  | sort -r | tail -n +"$((DAILY_KEEP + 1))" | xargs -r rm -f

# Rotate weekly backups (keep newest WEEKLY_KEEP)
find "${WEEKLY_DIR}" -maxdepth 1 -type f -name 'runecash-weekly-*.sql.gz' \
  | sort -r | tail -n +"$((WEEKLY_KEEP + 1))" | xargs -r rm -f

echo "Backup completed: ${DAILY_FILE}"
