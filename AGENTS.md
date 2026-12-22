# GPU Task Manager

Read SPEC.md and GLOSSARY.md before any task; use the glossary's terms in code, UI copy and docs. Recorded decisions are in docs/adr/.

Run `scripts/check.sh` before every commit and PR; it is the same check CI runs (tests, typecheck, ruff, shellcheck).

`gpu_task_manager/static/*.js` is built from `web/src`. Run `git config core.hooksPath .githooks` once per clone so the pre-commit hook rebuilds and stages it. After a conflict in those files, rebuild with `cd web && npm run build` and `git add gpu_task_manager/static/` instead of hand-merging.

The real hardware (two V100s on `llm-server`) is not reachable from the dev machine. Build the server so readings come through one module that a fake can stand in for in tests and local runs.

Real-machine samples (unit file, `systemctl` and `nvidia-smi` output, `/proc/meminfo`) live in `tests/fixtures/llm-server/`; build tests on them, and save anything the user pastes from the Machine there.

The `prototype/layouts` branch holds the throwaway layout prototype the page is based on (Layout 3, with four gauges per Card). It is reference only; build the real page fresh on `main`.
