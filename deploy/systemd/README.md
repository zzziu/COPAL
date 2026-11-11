# systemd user units

Runs COPAL as background services owned by your login account: they come up at
boot, restart if a process dies, and start in the right order. No root needed —
these install into systemd's *user* instance, so they touch nothing outside your
account and leave other people's services on a shared host alone.

This is the alternative to `./scripts/start.sh`. Use one or the other, not both:
if the units are running and you also run `start.sh`, the second one fails on a
port conflict, and stopping a process by hand just makes systemd start it again.

## Install

```bash
./scripts/install_units.sh              # show what would be installed
./scripts/install_units.sh --apply      # install
systemctl --user start copal.target     # start everything
```

The templates carry `@PROJECT_ROOT@`, which the installer replaces with wherever
this repository actually lives (derived from the script's own path). Installing
from `/opt/copal` or `~/work/COPAL` works the same as from `~/COPAL`.

Units whose program is missing are skipped rather than installed — an installed
unit that cannot start just retries every 5 seconds and fills the log. Redis and
the reverse proxy are optional, so a plain `./scripts/install.sh` install ends up
with three units (warmup, api, ui) and that is a complete, working setup.

## Units

| Unit | Type | What it runs | Optional |
|---|---|---|---|
| `copal-redis` | simple | `svc/bin/redis-server config/redis.conf` | yes — without it sessions live in process memory and are lost on restart |
| `copal-warmup` | oneshot | `scripts/warmup.sh` | no, but it exits 0 even if Ollama is down |
| `copal-api` | simple | uvicorn on `API_PORT` (default `:8000`) | no |
| `copal-ui` | simple | streamlit on `STREAMLIT_PORT` (default `:8501`) | no |
| `copal-proxy` | simple | `svc/sbin/nginx -c config/nginx.conf` | yes — the only thing that makes COPAL reachable from outside the host |

Ports and bind addresses are filled in from `.env` (`API_PORT`, `STREAMLIT_PORT`, `BIND_HOST`/`API_BIND`/`UI_BIND`,
default loopback) when the units are installed — rerun `./scripts/install_units.sh --apply` after changing them.

`copal.target` pulls in whichever of these were installed. Ordering comes from
`After=`: redis → warmup → api → ui → proxy.

## Everyday commands

```bash
systemctl --user start copal.target       # start
systemctl --user stop copal.target        # stop
systemctl --user restart copal-api        # restart one service
systemctl --user status 'copal-*'         # what is running
journalctl --user -u copal-api -f         # follow systemd's view

tail -f logs/api.log                      # the app's own log
```

`StandardOutput=append:` sends each service's output to `logs/*.log`, the same
files `start.sh` writes, so `./scripts/logs.sh` keeps working.

## Starting at boot

Enabling `copal.target` is not enough on its own. A user systemd instance
normally exits when your last session closes, so services would stop when you log
out and would not come back after a reboot. `linger` keeps the instance alive:

```bash
sudo loginctl enable-linger $USER     # once, needs root
```

The installer checks this and says so if it is off. Without it the units still
work fine — you just start them yourself after logging in.

## Configuration

The units read `.env` through `EnvironmentFile=`, so secrets stay in one place
and never appear in a unit file.

**The bind address is set in the unit, not in `.env`.** `copal-api` and
`copal-ui` name `--host` / `--server.address` directly on the `ExecStart` line —
`BIND_HOST` in `.env` is read by `start.sh` and has no effect here. To change
where the units bind, edit `deploy/systemd/*.service.in`, then re-run
`./scripts/install_units.sh --apply` and restart. Editing the installed copy
under `~/.config/systemd/user/` works too, but the next `--apply` overwrites it.

## Uninstall

```bash
./scripts/install_units.sh --uninstall
```

Stops the services, removes the unit files, and leaves `.env`, `logs/` and the
rest of the project alone. It asks first if anything is currently running.

`systemctl --user` always talks to your real user manager, whatever
`XDG_CONFIG_HOME` says — so pointing that at a scratch directory to "test"
an uninstall would delete files somewhere harmless while genuinely stopping the
live services. The uninstall path refuses to run when the two disagree.
