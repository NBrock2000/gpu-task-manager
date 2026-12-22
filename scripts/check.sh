#!/usr/bin/env bash
# The one check to run before committing or opening a PR; CI runs the same.
#
#   scripts/check.sh
#
# Runs the server tests, the page tests and typecheck, ruff and shellcheck.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

step() { printf '\n== %s\n' "$*"; }

if [ ! -d web/node_modules ]; then
  step "npm ci (web/node_modules is missing)"
  (cd web && npm ci)
fi

step "pytest"
uv run pytest -q

step "page tests"
(cd web && npm test)

step "page typecheck"
(cd web && npm run typecheck)

step "ruff"
uv run ruff check .
uv run ruff format --check .

step "shellcheck"
uv run shellcheck install.sh scripts/*.sh .githooks/pre-commit

printf '\nAll checks passed.\n'
