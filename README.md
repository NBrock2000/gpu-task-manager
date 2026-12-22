# GPU Task Manager

A one-page web app showing what the Cards on one Linux Machine are doing. See [SPEC.md](SPEC.md) for what it does and [GLOSSARY.md](GLOSSARY.md) for the terms.

## Install on the Machine

On the Ubuntu Machine with the Cards (it needs the NVIDIA driver and Python 3.11+; Node is not needed):

```sh
git clone https://github.com/NBrock2000/gpu-task-manager.git
cd gpu-task-manager
sudo ./install.sh
```

The page is then at `http://<machine>:7070` from any computer on the home network, and it starts again after a reboot. It runs as the ordinary user `gpu-task-manager`. Settings live in `/etc/gpu-task-manager/config.toml`; after editing, run `sudo ./install.sh` again (or `sudo systemctl restart gpu-task-manager`). `./install.sh --dry-run` shows what the script would do without changing anything.

**Power password:** the first install asks for the power password, which the page needs before it changes a Card's Power limit. Only a salted hash of it is stored (`/etc/gpu-task-manager/power-password`). Reruns keep it; `sudo ./install.sh --change-power-password` sets a new one. The change itself goes through a small root-only helper at `/usr/local/libexec/gpu-task-manager/set-power-limit` that the service may run through sudo and that can do nothing but set one Card's Power limit inside its supported range (see [docs/adr/0001](docs/adr/0001-privileged-helper-for-power-limits.md)).

**Update:** in the same folder, `git pull` then `sudo ./install.sh`. Your settings are kept.

## Run it locally

```sh
uv run python -m gpu_task_manager
```

Then open http://localhost:7070. It runs with two simulated V100 Cards, so no NVIDIA hardware is needed. (`source = "nvml"` in the config file, or `--source nvml`, reads real Cards instead.)

The port is 7070 unless you change it, either in `config.toml` (copy `config.example.toml`) or with `--port 8080`. Use `--config path/to/file.toml` to read a config file from somewhere else. The config file also sets the temperature colors (amber and red thresholds for GPU and VRAM temperature); see `config.example.toml`.

### Read-only mode

For a Machine that can't or shouldn't change Power limits (for example a Docker container on a rented pod, which has no systemd or sudo), run without `install.sh`:

```sh
python -m gpu_task_manager --source nvml --read-only
```

or set `read_only = true` in the config file. The page then has no Power limit button and no "returns to X W after reboot" note, no power password or helper is needed, and `POST /api/power-limit` and `GET /api/power-unlock` answer 403 with a "read-only" message. Everything else works as usual.

### Other Machines

The page can also show other Machines, such as the RunPod pod (which runs its own install in read-only mode). Name each one with its install's address in the page's config file:

```toml
[other_machines]
Pod = "http://gpu-bridge-pod:7070"
```

The browser fetches each other Machine's readings and history directly, so that install must allow the page's address in its own config file:

```toml
allowed_origins = ["http://llm-server:7070"]
```

An other Machine that can't be reached shows one dimmed "Pod: not connected" line and comes back by itself once it answers. Other Machines never show a Power limit button.

### Try the Power limit setter

With simulated Cards, the power password is `power` (printed at startup) unless a `power-password` file sits next to the config file. Setting a Power limit changes only the simulated Card (both its live Power limit and its Boot power limit, as on the Machine).

To see the "returns to X W after reboot" note, pretend someone ran `nvidia-smi -i 1 -pl 250` by hand, which changes only the live Power limit:

```sh
uv run python -m gpu_task_manager --simulate-manual-power-limit 1:250
```

Card 1 then runs at 250 W with a Boot power limit of 180 W. Setting its Power limit from the page makes the two match again and the note goes away. Repeat the option for more Cards.

### Make a simulated Card overheat

To check the temperature colors and the Thermal throttle badge without real hardware, make a simulated Card run hot:

```sh
uv run python -m gpu_task_manager --simulate-hot-card 1
```

Card 1 then sits above the default red thresholds (GPU about 86–92 °C, VRAM about 96–99 °C) and reports Thermal throttle. Repeat the option to overheat more than one Card. Busy Cards that aren't hot still hit their Power limit now and then; that shows no badge.

## Run the tests

```sh
scripts/check.sh
```

It runs everything CI runs: the server tests (`uv run pytest`), the page tests and typecheck (`npm test` and `npm run typecheck` in `web/`), ruff and shellcheck. It runs `npm ci` in `web/` first if `web/node_modules` is missing; run `npm ci` there yourself after `package-lock.json` changes.

## Layout

| Path | What it is |
|---|---|
| `gpu_task_manager/readings.py` | The readings source interface: the one place Card and System memory readings come from. |
| `gpu_task_manager/simulated.py` | Simulated readings source (two V100 Cards) for tests and local runs. |
| `gpu_task_manager/nvml.py` | The real readings source: Cards and GPU Processes through NVML (`nvidia-ml-py`), process details and System memory from `/proc`. |
| `gpu_task_manager/server.py` | HTTP server: the page, `GET /api/readings` (latest sample) and `GET /api/history[?since=<time>]` (utilization history) as JSON, `POST /api/power-limit` and `GET /api/power-unlock`. Python stdlib only. |
| `gpu_task_manager/power.py` | Setting a Power limit: the `PowerLimitSetter` interface, the real one (runs the helper through sudo) and the 15-minute unlock after the power password. Simulated Cards set their own. |
| `gpu_task_manager/power_password.py` | Hashes and checks the power password (scrypt), one check at a time; after 5 wrong passwords in a minute it refuses attempts for a minute. |
| `helper/set_power_limit.py` | The root-only helper install.sh copies outside the clone: `set-power-limit CARD WATTS`, nothing else. It sets the live Power limit, then makes it the Card's Boot power limit by giving each Card its own `nvidia-smi -i N -pl W` line in `/etc/systemd/system/gpu-power-limit.service` (the original file is kept once as `gpu-power-limit.service.bak`). Several `ExecStart=` lines need `Type=oneshot`, so a unit without it is left alone. Exit 3 means the live change was made but that file was missing or in a shape it won't edit. |
| `gpu_task_manager/boot_power_limit.py` | Reads each Card's Boot power limit from `gpu-power-limit.service` (read-only; the helper keeps its own copy of the same rules). |
| `gpu_task_manager/history.py` | Samples the readings source about once a second on its own thread and keeps the last hour in memory. |
| `install.sh` | Installs or updates the app as a systemd service on the Machine. |
| `gpu_task_manager/config.py` | Reads the optional TOML config file. |
| `gpu_task_manager/__main__.py` | The command that starts the server. |
| `gpu_task_manager/static/` | What the browser gets: `index.html`, `style.css`, and the page script built from `web/src`. |
| `web/src/` | Page source (TypeScript). `render.ts` turns readings into HTML; `poll.ts` refreshes them every second; `powerSetter.ts` and `powerApi.ts` are the Power limit setter. |
| `tests/`, `web/test/` | Python and TypeScript tests. |

## The page script is built and committed

The Machine doesn't need Node. The TypeScript in `web/src` is compiled with `tsc` straight into `gpu_task_manager/static/` (one `.js` file per `.ts` file, no bundler), and those `.js` files are committed. After changing anything in `web/src`, run:

```sh
cd web && npm run build
```

and commit the result. A test (`web/test/build.test.ts`) fails if the committed `.js` is out of date.

A pre-commit hook does this for you: whenever a commit includes changes under `web/src`, it rebuilds and stages `gpu_task_manager/static/`. Turn it on once per clone:

```sh
git config core.hooksPath .githooks
```

The built `.js` files show no line diffs and are never merged line by line (`.gitattributes` marks them `merge=binary`, which git has built in, so nothing else needs setting up). After a merge or rebase conflict in one of them, rebuild instead of editing it: `cd web && npm run build`, then `git add gpu_task_manager/static/`.

The server needs Python 3.11+ and `nvidia-ml-py` (only used when reading real Cards).
