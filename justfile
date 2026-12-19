# RuneCash root task runner (single gate entry point)
set shell := ["bash", "-euo", "pipefail", "-c"]

export RUNECASH_E2E_LOG_DIR := env_var_or_default("RUNECASH_E2E_LOG_DIR", "/tmp/runecash-e2e")

# Default recipe lists available targets
default:
    @just --list

# Unified local gate across contracts, mobile, server, and sync (when present)
gate:
    @just contracts-test
    @just mobile-gate
    @just server-gate
    @just sync-e2e
    @just migration-e2e

# Validate frozen M0 contracts and executable JSON reference scenarios
contracts-test:
    @python3 scripts/validate_contracts.py

# Track A: Rust workspace format, clippy, and core tests
mobile-gate:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
    if [ ! -f mobile/Cargo.toml ]; then
      python3 scripts/e2e_summary.py --suite mobile --scenario gate --skip "mobile/ workspace not scaffolded yet (M1)"
      exit 0
    fi
    python3 scripts/e2e_summary.py --suite mobile --scenario fmt -- cargo fmt --manifest-path mobile/Cargo.toml --all -- --check
    python3 scripts/e2e_summary.py --suite mobile --scenario clippy -- cargo clippy --manifest-path mobile/Cargo.toml --workspace --all-targets -- -D warnings
    python3 scripts/e2e_summary.py --suite mobile --scenario test -- cargo test --manifest-path mobile/Cargo.toml --workspace

# Track A: Headless Rune E2E scenario suite (element trees + scripted interactions)
mobile-e2e:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
    if [ ! -f mobile/Cargo.toml ]; then
      python3 scripts/e2e_summary.py --suite mobile --scenario e2e --skip "mobile/ workspace not scaffolded yet (M1)"
      exit 0
    fi
    if [ -x mobile/scripts/run-e2e.sh ]; then
      python3 scripts/e2e_summary.py --suite mobile --scenario e2e -- bash mobile/scripts/run-e2e.sh
    else
      python3 scripts/e2e_summary.py --suite mobile --scenario e2e -- cargo test --manifest-path mobile/Cargo.toml -p runecash-app --test '*'
    fi

# Track A: Headless Rune PNG visual capture set (intentionally outside gate)
mobile-visual:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
    if [ ! -f mobile/Cargo.toml ]; then
      python3 scripts/e2e_summary.py --suite mobile --scenario visual --skip "mobile/ workspace not scaffolded yet (M1)"
      exit 0
    fi
    if [ -x mobile/scripts/capture-visuals.sh ]; then
      python3 scripts/e2e_summary.py --suite mobile --scenario visual -- bash mobile/scripts/capture-visuals.sh
    else
      echo "mobile/scripts/capture-visuals.sh not found yet (add during M1 UI implementation)" >&2
      exit 1
    fi

# Track A: Build signed Gradle-free Android debug APK (arm64-v8a)
android-apk:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
    if [ ! -f mobile/Cargo.toml ]; then
      python3 scripts/e2e_summary.py --suite mobile --scenario android-apk --skip "mobile/ workspace not scaffolded yet (M1)"
      exit 0
    fi
    if [ -x mobile/scripts/build-android-apk.sh ]; then
      python3 scripts/e2e_summary.py --suite mobile --scenario android-apk -- bash mobile/scripts/build-android-apk.sh
    else
      echo "mobile/scripts/build-android-apk.sh not found yet (add during M1 mobile packaging)" >&2
      exit 1
    fi

# Track B: Python API + MCP lint, typecheck, and integration gate
server-gate:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
    if [ ! -f server/pyproject.toml ]; then
      python3 scripts/e2e_summary.py --suite server --scenario gate --skip "server/ not scaffolded yet (M1)"
      exit 0
    fi
    python3 scripts/e2e_summary.py --suite server --scenario lint -- uv run --directory server ruff check .
    python3 scripts/e2e_summary.py --suite server --scenario test -- uv run --directory server pytest -q

# Track B: Full Docker Compose + PostgreSQL + MCP E2E suite
server-e2e:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
    if [ ! -f server/pyproject.toml ]; then
      python3 scripts/e2e_summary.py --suite server --scenario e2e --skip "server/ not scaffolded yet (M1)"
      exit 0
    fi
    if [ -x server/scripts/run-e2e.sh ]; then
      python3 scripts/e2e_summary.py --suite server --scenario e2e -- bash server/scripts/run-e2e.sh
    else
      python3 scripts/e2e_summary.py --suite server --scenario e2e -- uv run --directory server pytest -q tests/e2e
    fi

# Track B: Write-free deployed VPS health smoke check (intentionally outside gate)
server-smoke url:
    #!/usr/bin/env bash
    set -euo pipefail
    python3 scripts/e2e_summary.py --suite server --scenario smoke -- curl -fsS "{{url}}/api/v1/health"

# M2: Two-halves sync E2E (real mobile store/sync + FastAPI + PostgreSQL Compose)
sync-e2e:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
    if [ ! -x scripts/run-sync-e2e.sh ]; then
      python3 scripts/e2e_summary.py --suite sync --scenario e2e --skip "two-halves sync harness not implemented yet (M2)"
      exit 0
    fi
    python3 scripts/e2e_summary.py --suite sync --scenario e2e -- bash scripts/run-sync-e2e.sh

# Track C: One-time Money Keeper -> runecash_snapshot.json migration E2E suite
migration-e2e:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
    if [ ! -f tools/mk_to_runecash/pyproject.toml ]; then
      python3 scripts/e2e_summary.py --suite migration --scenario e2e --skip "tools/mk_to_runecash not scaffolded yet (M1)"
      exit 0
    fi
    python3 scripts/e2e_summary.py --suite migration --scenario e2e -- uv run --directory tools/mk_to_runecash pytest -q
