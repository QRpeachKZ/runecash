# docs/handover.md — передача контекста между сессиями

> Обновлено по факту состояния диска и прогонов 2027-01-02. Секреты и токены сюда не включены — указаны только имена переменных и пути.

## Objective

Завершить M2/M3 приемку RuneCash: выравнивание мобильных tombstone-категорий (`L-1` / D-016), сквозной двухполовинный Sync E2E без моков (`just sync-e2e`), аудит P-014, сборку подписанного компактного Android APK (debug + release) и актуализацию документации/решений.

## Where it stands

- **Ветка:** `feat/m2-m3-sync-e2e-and-acceptance` (ответвлена от `main` @ `4e79738`, содержащей смерженные PR #1, #2, #3, #4).
- **Этап `PLAN.md`:** M0, M1, M2 и M3 завершены локально; все 5 сьютов `just gate` проходят с кодом 0 и без единого `SKIP`.
- **Реализовано в этой ветке:**
  - `mobile/`: `MIGRATION_0003` (`PRAGMA user_version = 3`) с `WITH RECURSIVE`-проверкой циклов и tombstone-совместимыми триггерами; обновлены `Category::validate_against_parent`, `SnapshotV1::validate_with_context`, `validate_category_in_tx`, `validate_category_batch_in_tx`, топологическая сортировка в `upsert_categories_coordinated_tx`, регрессионный тест в `store_contracts.rs`; добавлена подкоманда `create-transfer` в `runecash-sync-cli`.
  - `scripts/run-sync-e2e.sh` + `scripts/sync_e2e.py`: реальный двухполовинный Sync E2E на изолированном Compose-проекте `runecash-e2e-sync` (8 сквозных сценариев с `trap ... EXIT` очисткой).
  - `mobile/Cargo.toml` + `mobile/scripts/build-android-apk.sh`: добавлен компактный `[profile.release]` и флаг `--release` для `arm64-v8a` APK.
  - Документация: добавлены `D-014`, `D-015`, `D-016` в `docs/decisions.md`, обновлены `PLAN.md` и `docs/handover.md`, добавлен корневой `README.md`.
- **В продакшене (VPS):** не задеплоено (требует подтверждения и секретов `.env` от владельца по `AGENTS.md` § 6).

## Evidence

Все проверки запущены на финальном коде этой ветки; ни одного фонового контейнера `runecash-*` после завершения не осталось (`docker ps -a` пуст).

| Проверка | Команда | Результат (код / числа / время) | Лог / артефакт |
|---|---|---|---|
| Frozen Contracts | `just contracts-test` | exit 0 · 5/5 PASS · 2 ms | `/tmp/runecash-e2e/contracts/` |
| Mobile Gate | `just mobile-gate` | exit 0 · fmt 216 ms, clippy 219 ms, test 723 ms (36 passed, 0 failed) | `/tmp/runecash-e2e/mobile/{fmt,clippy,test}.log` |
| Server Gate | `just server-gate` | exit 0 · lint 23 ms, test 96943 ms (25 passed, 0 failed, Compose E2E) | `/tmp/runecash-e2e/server/{lint,test}.log` |
| Two-Halves Sync E2E | `just sync-e2e` | exit 0 · 8/8 journeys PASS (включая двунаправленный Journey 7) · 29300 ms | `/tmp/runecash-e2e/sync/e2e.log` |
| Track C Migration E2E | `just migration-e2e` | exit 0 · 28 passed, 0 failed · 9707 ms | `/tmp/runecash-e2e/migration/e2e.log` |
| Full Root Gate | `just gate` | exit 0 · все 5 сьютов, 0 SKIP | `/tmp/runecash-e2e/` |
| Headless Rune UI E2E | `just mobile-e2e` | exit 0 · 7/7 checks PASS · 9815 ms | `/tmp/runecash-e2e/mobile/e2e.log` |
| Headless Rune Visual PNGs | `just mobile-visual` | exit 0 · 6/6 PNGs captured · 15405 ms | `/tmp/runecash-e2e/visual/01..06-*.png` |
| Android Debug APK | `just android-apk` | exit 0 · 159,859,169 B (152.5 MiB) · `zipalign -P 16` + `apksigner` OK · 38234 ms | `mobile/dist/runecash-debug.apk` (gitignored) |
| Android Release APK | `bash mobile/scripts/build-android-apk.sh --release` | exit 0 · 27,632,097 B (26.35 MiB, SHA-256 `35ded46bf227b8e7cc635fd5add1a1aeaa7600e5de219aa7f564370d032d1343`) · `zipalign -P 16` + `apksigner` + `JNI_OnLoad` OK | `mobile/dist/runecash-release.apk` + Shared File Space `deliverables/runecash-android-apk.zip` v2 (13.62 MiB) |
| P-014 Audit | Grep/Glob по `mobile/`, `server/`, `tools/` | 0 `#[cfg(test)]`, 0 `tests/unit/`; только долговечные контрактные/E2E-сьюты | — |

## Left to do

1. Провести финальное ревью и смержить M2/M3 PR (`feat/m2-m3-sync-e2e-and-acceptance` → `main`).
2. По подтверждению человека подготовить боевой `server/deploy/.env` (переменные из `server/deploy/.env.example`) и развернуть стек на VPS (`docker compose up -d --build`) + настроить cron для `server/deploy/backup.sh`.
3. Выполнить разовую миграцию реальных выгрузок Money Keeper через `mk-to-runecash` и при желании переподписать release APK продовым keystore (`RUNECASH_KEYSTORE`).

## Open decisions

- Блокирующих открытых решений нет. Решения `D-014`, `D-015` и `D-016` зафиксированы в `docs/decisions.md`.
- Вопрос архивации `tools/mk_to_runecash` решается владельцем после завершения реального переезда с Money Keeper.

## Where things are

- **Worktree:** `/home/factory-user/worktrees/runecash-m2-m3` (ветка `feat/m2-m3-sync-e2e-and-acceptance`).
- **Toolchain env:** `/etc/profile.d/runecash-toolchain.sh` (автоматически подгружается рецептами `justfile`).
- **APK артефакт (Shared File Space):** `deliverables/runecash-android-apk.zip` (13.62 MiB; содержит `runecash-release.apk` + `INSTALL.txt` с SHA-256 и инструкцией `adb install`).
- **Логи и PNG-кадры:** `/tmp/runecash-e2e/`.
- **Шаблон секретов VPS (без значений):** `server/deploy/.env.example` (`POSTGRES_PASSWORD`, `RUNECASH_MOBILE_TOKEN`, `RUNECASH_AGENT_TOKENS_JSON`, `RUNECASH_HERMES_TOKEN`, `RUNECASH_MCP_HERMES_AUTH_TOKEN`).
- **Запущенные процессы / контейнеры:** нет (все E2E Compose-стеки остановлены с `down -v --remove-orphans`).

## Next action

- Проверить открытый PR ветки `feat/m2-m3-sync-e2e-and-acceptance` в `main` и после мержа приступить к развёртыванию `server/deploy/` на VPS по `README.md` и `server/deploy/README.md`.

---

**Как начать следующую сессию:** прочитай `AGENTS.md`, `PLAN.md`, `docs/handover.md` и начни с раздела `Next action`.
