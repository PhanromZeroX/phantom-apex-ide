# Apex daemon — live on a host

Read-only HTTP service: `/health` (public), `/status`,
`/display/central|left|right` (header `X-Apex-Key` required when
`APEX_DAEMON_KEY` is set — always set it on a public host).
POST /ticket is refused: tickets go through `apex_cli.py`.

- **Render:** use `render.yaml` as a Blueprint, set
  `APEX_DAEMON_KEY` in the dashboard. Free tier sleeps when idle.
- **Codespaces:** run `start-daemon.sh` (or `.ps1`), forward port
  8765. Add to devcontainer `postStartCommand` to auto-start:
  `"postStartCommand": "bash ide-pack/daemon/start-daemon.sh"`.
- **systemd:** copy `apex-daemon.service` to
  `~/.config/systemd/user/`, adjust WorkingDirectory, then
  `systemctl --user enable --now apex-daemon`.
- **Local:** `python3 level6/city/apex_daemon.py` then
  `curl localhost:8765/health`.

Display badge reads the heartbeat file: fresh = ONLINE,
stale/absent = OFFLINE. State file is never rewritten by serving.
