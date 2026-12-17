# Power limit changes go through a small root-only helper

Changing a Card's Power limit needs root; everything else the app does (reading Cards, GPU Processes, System memory) does not. We run the web service as an ordinary user and give it one narrow privileged helper that can only set a Power limit on a named Card, rather than running the whole web service as root. A bug or exposed page in the web service then cannot do anything as root beyond changing a Power limit within the Card's own supported range.

Considered: running the whole service as root (simplest, but every web request would run with full control of the VM), and a sudoers rule letting the service user run `nvidia-smi -pl` (close, but grants the whole `nvidia-smi` command line rather than one operation).
