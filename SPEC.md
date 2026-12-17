# GPU Task Manager: Spec

A one-page web app that shows what the graphics cards on one Linux machine are doing: which GPU Processes are using each Card, and how hard each Card is working. Think of Windows Task Manager's Processes and Performance tabs on a single page, for GPUs only.

Terms in capitals (Card, VRAM, GPU Process, Power limit, Boot power limit, Thermal throttle, Machine) are defined in [GLOSSARY.md](GLOSSARY.md).

## Target machine

- `llm-server`: an Ubuntu VM on TrueNAS with two Tesla V100-SXM2-32GB Cards passed straight through to it (PCI `00:07.0` and `00:08.0`).
- NVIDIA driver 580.196.07, CUDA 13.0, persistence mode on.
- GPU workloads run directly on the VM, not in containers.
- Each Card's Power limit is currently 180 W (the Card supports 150–300 W). It is set at boot by `/etc/systemd/system/gpu-power-limit.service`.

## The page

The layout is "Per-card columns": Layout 3 in the prototype, on the `prototype/layouts` branch.

**Top strip**
- System memory: used / total.
- VRAM across all Cards: used / total, as one bar split by Card, with each Card's share labeled.

**One column per Card**, side by side, stacking on a narrow screen:
- Header: Card number and model name. A red **Thermal throttle** badge appears only while the Card reports it is slowing down because it is too hot. Slowing down because of the Power limit is expected and is not flagged.
- Four gauges: Utilization %, VRAM used (of 32 GB), GPU temperature, VRAM temperature.
- A utilization graph covering recent history.
- Power draw vs Power limit, SM and memory clocks.
- A "Power limit" button (see Power limits below).
- A note such as "returns to 250 W after reboot" whenever the Card's live Power limit differs from its Boot power limit.
- The GPU Processes on that Card. Columns: PID, process name (full command line on hover), Linux user, VRAM used, and compute %. Click a column header to sort. Compute % comes from NVIDIA and is coarse, so it shows "n/a" when NVIDIA reports nothing for that second. A GPU Process using both Cards appears in both columns.

**Behavior**
- Readings update about once a second.
- The server keeps the last hour of readings in memory, so graphs survive a page reload. Nothing is stored on disk, and a restart clears the history.
- No fan speed: V100-SXM2 Cards are passively cooled.

**Temperature colors** (defaults, adjustable in the config file)

| Reading | Amber at | Red at |
|---|---|---|
| GPU temperature | 75 °C | 85 °C |
| VRAM temperature | 85 °C | 95 °C |

There are no notifications; color is the only alert.

## Power limits

- Each Card's Power limit can be set from the page to anything in that Card's own supported range (150–300 W for these Cards). The app adds no ceiling of its own.
- Changing it asks for the power password, set during install. After it's entered correctly, that browser stays unlocked for power changes for 15 minutes.
- A change from the page applies immediately **and** becomes that Card's Boot power limit, so it survives reboots. It does this by editing `gpu-power-limit.service`:
  - Before its first edit, the app saves a backup copy of the file.
  - It replaces the single `nvidia-smi -pl 180` line with one line per Card (`nvidia-smi -i 0 -pl …`, `nvidia-smi -i 1 -pl …`) and leaves the `nvidia-smi -pm 1` line untouched.
  - The file stays readable and editable by hand.
- A manual `nvidia-smi -pl` still works and changes only the live Power limit, as it does today. The page shows the mismatch note until the two agree again.
- Viewing the page needs no password.
- Setting the Power limit is the app's only action for now. Ending processes is out of scope, though more actions may be added later.

## Access

- Home network only, on port 7070 (changeable).
- No login to view the page.

## How it's built

- **Server:** Python, reading the Cards through NVIDIA's NVML library (`nvidia-ml-py`) rather than parsing `nvidia-smi` output.
- **Page:** TypeScript.
- **Running it:** the web service runs as an ordinary user under systemd and starts on boot. Power limit changes, including edits to `gpu-power-limit.service`, go through a small root-only helper that can do nothing else. See [docs/adr/0001](docs/adr/0001-privileged-helper-for-power-limits.md).
- **Install:** `git clone` on the VM, then `sudo ./install.sh`. The script sets up the service, the helper and the power password.
- **Update:** `git pull`, then `sudo ./install.sh` again.

## Out of scope

- Monitoring more than one Machine.
- Running in Docker.
- Long-term history (days or weeks); that would be a job for Prometheus/Grafana.
- Notifications.
- CPU monitoring.
- Ending processes.
