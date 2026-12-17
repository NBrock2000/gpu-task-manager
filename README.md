# GPU Task Manager

A one-page web app showing what the Cards on one Linux Machine are doing. See [SPEC.md](SPEC.md) for what it does and [GLOSSARY.md](GLOSSARY.md) for the terms.

## Run it locally

```sh
uv run python -m gpu_task_manager
```

Then open http://localhost:7070. It runs with two simulated V100 Cards, so no NVIDIA hardware is needed.

The port is 7070 unless you change it, either in `config.toml` (copy `config.example.toml`) or with `--port 8080`. Use `--config path/to/file.toml` to read a config file from somewhere else. The config file also sets the temperature colors (amber and red thresholds for GPU and VRAM temperature); see `config.example.toml`.

### Make a simulated Card overheat

To check the temperature colors and the Thermal throttle badge without real hardware, make a simulated Card run hot:

```sh
uv run python -m gpu_task_manager --simulate-hot-card 1
```

Card 1 then sits above the default red thresholds (GPU about 86–92 °C, VRAM about 96–99 °C) and reports Thermal throttle. Repeat the option to overheat more than one Card. Busy Cards that aren't hot still hit their Power limit now and then; that shows no badge.

## Run the tests

```sh
uv run pytest                 # server (Python)
cd web && npm install && npm test && npm run typecheck   # page (TypeScript)
```

## Layout

| Path | What it is |
|---|---|
| `gpu_task_manager/readings.py` | The readings source interface: the one place Card and System memory readings come from. |
| `gpu_task_manager/simulated.py` | Simulated readings source (two V100 Cards) for tests and local runs. |
| `gpu_task_manager/server.py` | HTTP server: the page, `GET /api/readings` (latest sample) and `GET /api/history[?since=<time>]` (utilization history) as JSON. Python stdlib only. |
| `gpu_task_manager/history.py` | Samples the readings source about once a second on its own thread and keeps the last hour in memory. |
| `gpu_task_manager/config.py` | Reads the optional TOML config file. |
| `gpu_task_manager/__main__.py` | The command that starts the server. |
| `gpu_task_manager/static/` | What the browser gets: `index.html`, `style.css`, and the page script built from `web/src`. |
| `web/src/` | Page source (TypeScript). `render.ts` turns readings into HTML; `poll.ts` refreshes them every second. |
| `tests/`, `web/test/` | Python and TypeScript tests. |

## The page script is built and committed

The Machine doesn't need Node. The TypeScript in `web/src` is compiled with `tsc` straight into `gpu_task_manager/static/` (one `.js` file per `.ts` file, no bundler), and those `.js` files are committed. After changing anything in `web/src`, run:

```sh
cd web && npm run build
```

and commit the result. A test (`web/test/build.test.ts`) fails if the committed `.js` is out of date.

The server has no runtime dependencies beyond Python 3.11+.
