# PLAN.md — RuneCash

План реализации, синхронизированный с этапами M0–M3 из `DESIGN.md` (§ 11). Здесь зафиксированы фактический статус, наблюдаемые доказательства прогонов и номера PR; архитектурный замысел — в `DESIGN.md`, решения — в `docs/decisions.md`.

Статус этапов: `[ ]` не начат · `[~]` в работе · `[x]` завершён (done-when подтверждён).

Текущий статус: **M0–M3 завершены локально и подтверждены сквозным `just gate` (все 5 сьютов, 0 пропусков)**. Готово к финальному ревью PR `feat/m2-m3-sync-e2e-and-acceptance` и последующему деплою на VPS по подтверждению человека.

---

## M0. Контракты и каркас

**Цель:** заморозить общие контракты и поднять минимальные каркасы обоих треков, чтобы M1 и M2 шли параллельно.

| Область | Работа | Статус | Доказательство / заметки |
|---|---|---|---|
| Общие контракты | Заморожены `contracts/domain-rules.md`, `contracts/sync-protocol.md`, `contracts/snapshot-v1.md` и исполняемые JSON fixtures в `contracts/scenarios/` | [x] | PR #1 (`351bc0f`), `just contracts-test` (5/5 сценариев PASS, 6ms) |
| Процесс | `AGENTS.md`, `CLAUDE.md`, `.agents/skills/`, `PLAN.md`, `docs/decisions.md`, `docs/handover.md`; корневой `justfile` с `just gate` и `scripts/e2e_summary.py` | [x] | PR #1 (`351bc0f`); решения D-012, D-013, P-001–P-016 |
| Трек A / B / C | Единая точка входа `just gate`, зафиксирован toolchain (Rust `1.99.1`, `anomalyco/rune` rev `332c6020`, Android NDK `30.0.16248370`, Python 3.12 + `uv`, Docker Compose) | [x] | PR #1 (`351bc0f`) |

---

## M1. Автономные MVP

**Цель:** каждый трек работает автономно; миграция даёт проверенный `runecash_snapshot.json`.

| Область | Работа | Статус | Доказательство / заметки |
|---|---|---|---|
| Трек A: Mobile | `runecash-domain`, `runecash-store` (SQLite WAL, встроенные миграции v1→v3), `runecash-sync` (`runecash-sync-cli`), `runecash-app` (Rune UI: Quick Add, История, Счета, Отчёты, Настройки, RU/EN, Light/Dark, импорт/экспорт `SnapshotV1`) | [x] | PR #4 (`4e79738`) + PR #5; `just mobile-gate` (fmt 216ms, clippy 219ms, test 723ms — 36/36 passed), `just mobile-e2e` (9815ms, 7/7 PASS), `just mobile-visual` (15405ms, 6 PNG) |
| Трек B: Server | `runecash_api` (FastAPI + PostgreSQL + Alembic `0001_initial` / `0002_deferrable_triggers`), реестр токенов `(origin, permissions)`, `audit_log`, `server_seq`, SQL-аналитика строго по валютам; `runecash_mcp` (`read_only` / `read_write`, fail-fast `origin`, Streamable HTTP Bearer auth + stdio, `SKILL.md`); Docker Compose + Caddy reverse-proxy + `backup.sh` | [x] | PR #3 (`77d8ff7`); `just server-gate` (lint 1085ms, test 97637ms — 25/25 Docker Compose E2E passed) |
| Трек C: Migration | `tools/mk_to_runecash`: `extract-categories` + `convert`, десятичная арифметика, сверка цепочки балансов и закрытия по каждому листу, UUIDv7, `origin = migration`, канонический `runecash_snapshot.json` | [x] | PR #2 (`e291879`); `just migration-e2e` (11800ms — 28/28 passed) |

---

## M2. Стыковка (Sync)

**Цель:** детерминированная синхронизация Local-First Push/Pull и проверка конфликтов на реальных половинах.

| Область | Работа | Статус | Доказательство / заметки |
|---|---|---|---|
| Выравнивание tombstone-категорий (`L-1`) | `MIGRATION_0003` (`PRAGMA user_version = 3`), цикл-проверка в SQLite-триггере и `runecash-domain` / `runecash-store`, выравнивание с серверным `0002_deferrable_triggers` (D-016) | [x] | M2/M3 PR (`feat/m2-m3-sync-e2e-and-acceptance`); регрессионный тест `store_category_tombstone_allows_narrowed_or_reparented_root_and_rejects_cycles` + Journey 7 в `just sync-e2e` |
| Сквозной двухполовинный Sync E2E (`just sync-e2e`) | `scripts/run-sync-e2e.sh` + `scripts/sync_e2e.py` на реальном Docker Compose (`runecash-e2e-sync`) + `runecash-sync-cli` + headless `runecash-app` + `mk-to-runecash` + реальные MCP-клиенты (`read_write` и `read_only`) | [x] | M2/M3 PR (`feat/m2-m3-sync-e2e-and-acceptance`); `just sync-e2e` (32027ms — 8/8 journeys PASS: Track C bootstrap, офлайн-операции, Caddy proxy + idempotent noop, MCP parity/writes, server→mobile pull + Rune UI tree, LWW client-wins & server-wins repair-pull + `audit_log`, L-1 tombstone round-trip, Docker restart resilience) |

---

## M3. Стабилизация

**Цель:** полировка, эксплуатационная зрелость, очистка временных unit-тестов (P-014), финальный подписанный Android APK и документация.

| Область | Работа | Статус | Доказательство / заметки |
|---|---|---|---|
| Аудит тестов (P-014) | Проверка `mobile/`, `server/`, `tools/mk_to_runecash/` на отсутствие временных `#[cfg(test)]` и `tests/unit/` | [x] | PR #5: 0 временных модулей; оставлены только долговечные контрактные, интеграционные и E2E-наборы (36 Rust + 25 Server E2E + 28 Migration E2E + 8 Two-Halves Sync E2E + 7 Headless Mobile E2E) |
| Android APK (`arm64-v8a`) | Добавлен компактный `[profile.release]` (`opt-level = "z"`, `lto = "thin"`, `strip = "symbols"`) и флаг `--release` в `mobile/scripts/build-android-apk.sh` (пароли подписи через `env:KS_PASS`/`env:KEY_PASS`); собраны и проверены `zipalign -c -P 16 4` + `apksigner verify` для debug и release APK | [x] | PR #5: `runecash-debug.apk` (159,859,169 B / 152.5 MiB, `just android-apk` 38234ms), `runecash-release.apk` (27,632,097 B / 26.35 MiB, SHA-256 `35ded46b...343`, `JNI_OnLoad` проверен); архив `deliverables/runecash-android-apk.zip` v2 (13.62 MiB) опубликован в Shared File Space |
| Бэкапы и эксплуатационная документация | `server/deploy/backup.sh` (14 daily + 4 weekly) проверен в `test_backup_script_creates_valid_gzipped_dump`; обновлены `docs/decisions.md` (D-014–D-016), `PLAN.md`, `docs/handover.md`, создан корневой `README.md` | [x] | PR #3 + PR #5 (`feat/m2-m3-sync-e2e-and-acceptance`); утилита `tools/mk_to_runecash` сохранена до фактического переезда владельца |
| Полный `just gate` | `contracts-test` + `mobile-gate` + `server-gate` + `sync-e2e` + `migration-e2e` без пропусков | [x] | `just gate` exit 0 (~137s суммарно: contracts 2ms, mobile 1.2s, server 97.0s, sync-e2e 29.3s, migration-e2e 9.7s) |

---

## Текущее состояние и следующий шаг владельца

- Все этапы M0–M3 реализованы и подтверждены локально (`just gate`, `just mobile-e2e`, `just mobile-visual`, `just android-apk`, `--release` APK).
- Деплой Docker Compose на продовый VPS, генерация боевых секретов `.env`, финальное принятие PR и переезд реальных выгрузок Money Keeper остаются за человеком (`AGENTS.md` § 6).
