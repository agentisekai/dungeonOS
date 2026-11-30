#!/usr/bin/env bash
# DungeonOS one-machine preview: the one setup command.
#
#   ./setup.sh                 asks five questions, then installs, starts and tests
#   ./setup.sh --yes           takes every default without asking
#
# For Ubuntu 22.04 or 24.04 with an NVIDIA card (16 GB): plain Linux, or Ubuntu inside WSL2 on Windows 11.
# Also runs inside a small Linux VM on another system, with the model on the host (--model-link).
# Re-runnable: a second run repairs or updates the same install and keeps its data.
#
# Options (each is also a line in <home>/settings.json afterwards):
#   --home DIR            where DungeonOS lives                       default ~/dungeonos
#   --port N              console and engine port on this machine     default 8090 (next free one if taken)
#   --model-server URL    your Ollama on this machine                 default http://127.0.0.1:11434
#   --model NAME          which of its models to use                  default gpt-oss:20b if it is there, else you pick
#   --model-link HOST:PORT  your Ollama is on the machine that hosts this Linux (a VM's host): reach it through a link
#   --standing-rooms N    sealed rooms kept ready (default 100; fewer on a small machine)
#   --install-ollama      install Ollama when none answers (asked about when you run without --yes)
#   --fetch-model         fetch the chosen model when Ollama does not have it
#   --no-model-download   never install Ollama or fetch a model
#   --work DIR            the folder Fox may read and write           default <home>/data/work
#   --pathfinder on|off   Pathfinder (unfinished, labelled, offered and started only on a yes)   default on
#   --agent NAME          auto, claude-code, codex or none: the signed-in agent that plans, scouts and is player 2   default auto
#   --agent-command PATH  the full path of that agent's program, when it is not on PATH (with --agent claude-code or codex)
#   --no-tests            install the modules without running their Tests
#   --connect             register the engine with Claude Code / Codex when found
#   --service NAME        systemd service name                        default dungeonos
#   --database NAME       PostgreSQL database name                    default dungeonos
#   --docker-no-network   when setup installs Docker itself: no bridge, no firewall rules (rooms never use the network)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
VERSION=$(cat "$HERE/VERSION")
HOME_DIR=${DUNGEONOS_HOME:-$HOME/dungeonos}
PORT=8090; MODEL_SERVER=http://127.0.0.1:11434; MODEL=gpt-oss:20b; WORK=; PATHFINDER=on
SERVICE=dungeonos; DATABASE=dungeonos; YES=0; TESTS=1; MODEL_DOWNLOAD=ask; CONNECT=ask; DOCKER_NO_NETWORK=0; PORT_GIVEN=0
MODEL_GIVEN=0; INSTALL_OLLAMA=0; MODEL_LINK=; STANDING=; AGENT=auto; AGENT_GIVEN=0; AGENT_CMD=; AGENT_CMD_GIVEN=; AGENT_WORK=; BRIDGE_PORT=18470
# "low" thinking for a model that has a thinking mode, none for one that has not (Ollama refuses the setting otherwise)
think_for() { curl -fsS -m 8 "$MODEL_SERVER/api/show" -d "{\"model\": \"$MODEL\"}" 2>/dev/null | grep -o '"capabilities": *\[[^]]*\]' | grep -q '"thinking"' && echo low || echo ""; }
model_size() { [ "$1" = gpt-oss:20b ] && echo "13.8 GB" || echo "Ollama shows the size as it fetches"; }
while [ $# -gt 0 ]; do
  case "$1" in
    --home) HOME_DIR=$2; shift 2;; --port) PORT=$2; PORT_GIVEN=1; shift 2;; --model-server) MODEL_SERVER=$2; shift 2;;
    --model) MODEL=$2; MODEL_GIVEN=1; shift 2;; --model-link) MODEL_LINK=$2; shift 2;; --standing-rooms) STANDING=$2; shift 2;; --work) WORK=$2; shift 2;; --pathfinder) PATHFINDER=$2; shift 2;;
    --service) SERVICE=$2; shift 2;; --database) DATABASE=$2; shift 2;;
    --yes|-y) YES=1; shift;; --no-tests) TESTS=0; shift;; --no-model-download) MODEL_DOWNLOAD=no; shift;; --fetch-model) MODEL_DOWNLOAD=yes; shift;; --install-ollama) INSTALL_OLLAMA=1; MODEL_DOWNLOAD=yes; shift;;
    --connect) CONNECT=yes; shift;; --docker-no-network) DOCKER_NO_NETWORK=1; shift;;
    --agent) AGENT=$2; AGENT_GIVEN=1; shift 2;; --agent-command) AGENT_CMD_GIVEN=$2; AGENT_GIVEN=1; shift 2;;
    -h|--help) sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'; exit 0;;
    *) echo "unknown option: $1 (try --help)"; exit 2;;
  esac
done
HOME_DIR=$(mkdir -p "$HOME_DIR" && cd "$HOME_DIR" && pwd)
say()  { printf '\n== %s\n' "$*"; }
note() { printf '   %s\n' "$*"; }
stop() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
ask()  { # ask "question" default  -> answer in REPLY (default when --yes or no terminal)
  if [ "$YES" = 1 ] || [ ! -t 0 ]; then REPLY=$2; return; fi
  read -r -p "$1 [$2] " REPLY; REPLY=${REPLY:-$2}
}
port_free() { ! (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
IS_WSL=0; grep -qi microsoft /proc/version 2>/dev/null && IS_WSL=1

say "DungeonOS preview $VERSION: checking this machine"
ls "$HERE"/python/cpython-*-linux-"$(uname -m)".tar.gz >/dev/null 2>&1 || stop "this bundle is built for another machine type; this machine is $(uname -m)"
OS_KEY=$( (. /etc/os-release 2>/dev/null; echo "${ID:-}:${VERSION_ID:-}") ); OS_NAME=$( (. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown}") )
case "$OS_KEY" in ubuntu:22.04|ubuntu:24.04) note "system: $OS_NAME";;
  *) note "system: $OS_NAME. Proven on Ubuntu 24.04 only; continuing.";; esac
[ "$(id -u)" != 0 ] || stop "run setup as your own user, not root (it asks for sudo where it needs it)"
if [ ! -d /run/systemd/system ]; then
  [ "$IS_WSL" = 1 ] && stop "systemd is off in this Ubuntu. Add the two lines '[boot]' and 'systemd=true' to /etc/wsl.conf, run 'wsl --shutdown' in Windows, open Ubuntu again and run setup again."
  stop "systemd is not running here; the engine is installed as a systemd service"
fi
sudo -n true 2>/dev/null || sudo -v || stop "sudo is needed to install packages and the service"
( cd "$HERE" && sha256sum --quiet -c MANIFEST.sha256 ) || stop "the bundle does not match its own MANIFEST.sha256: download it again"
note "bundle files match the manifest"
FREE_GB=$(df -BG --output=avail "$HOME_DIR" | tail -1 | tr -dc 0-9)
[ "$FREE_GB" -ge 8 ] || stop "only ${FREE_GB} GB free under $HOME_DIR; at least 8 GB is needed without the model, 25 GB with it"
if [ -n "$MODEL_LINK" ]; then note "the model runs outside this Linux ($MODEL_LINK); no graphics card is needed in here"
elif command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
  GPU=$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -1); note "graphics card: $GPU"
  GPU_MB=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1)
  [ "$GPU_MB" -ge 15000 ] || note "WARNING: the shipped modules are proven on a 16 GB card only; this card has ${GPU_MB} MiB"
else
  note "WARNING: no NVIDIA card is visible (nvidia-smi). The model would run on the processor, about 60 times slower."
fi

say "Five questions (Enter takes the default)"
ask "1. Where should DungeonOS keep its work?" "$HOME_DIR"; HOME_DIR=$(mkdir -p "$REPLY" && cd "$REPLY" && pwd)
if [ -n "$MODEL_LINK" ]; then
  # the model server is outside this Linux; the engine reaches it through a watched link on a local port
  MODEL_SERVER=http://127.0.0.1:11500; MODEL_DOWNLOAD=no; MODEL_GIVEN=1
  note "model server: $MODEL_LINK, reached through a link on $MODEL_SERVER; model $MODEL"
else
ask "2. Where is your Ollama, the program that runs the model? (an address on this machine)" "$MODEL_SERVER"; MODEL_SERVER=$REPLY
fi
# DungeonOS uses the Ollama and the models you already have. It installs or fetches only when you say yes here;
# without a terminal (--yes) it does neither unless --install-ollama or --fetch-model was given.
[ "$YES" = 1 ] || [ ! -t 0 ] && [ "$MODEL_DOWNLOAD" = ask ] && MODEL_DOWNLOAD=no
MODEL_UP=0; curl -fsS -m 4 "$MODEL_SERVER/api/version" >/dev/null 2>&1 && MODEL_UP=1
MODELS=""
[ "$MODEL_UP" = 0 ] || MODELS=$(curl -fsS -m 8 "$MODEL_SERVER/api/tags" 2>/dev/null | python3 -c 'import json,sys; print("\n".join(m["name"] for m in json.load(sys.stdin).get("models", [])))' 2>/dev/null || true)
TESTED_NOTE="the shipped modules were tested with gpt-oss:20b on a 16 GB card; another model may clear fewer steps, and the Tests at the end show what it does on this machine"
if [ -n "$MODELS" ]; then
  note "Ollama answers at $MODEL_SERVER. Models it has:"; echo "$MODELS" | sed 's/^/      /'
  if [ "$MODEL_GIVEN" = 0 ]; then
    DEFAULT=$(echo "$MODELS" | grep -x "gpt-oss:20b" || echo "$MODELS" | head -1)
    ask "3. Which model should DungeonOS use? ($TESTED_NOTE)" "$DEFAULT"; MODEL=$REPLY
  fi
  if echo "$MODELS" | grep -qx "$MODEL"; then MODEL_DOWNLOAD=no
  elif [ "$MODEL_DOWNLOAD" = ask ]; then ask "   $MODEL is not in your Ollama. Fetch it now ($(model_size "$MODEL"))? yes/no" yes; MODEL_DOWNLOAD=$REPLY; fi
elif [ "$MODEL_UP" = 1 ]; then
  note "Ollama answers at $MODEL_SERVER but has no model yet."
  if [ "$MODEL_DOWNLOAD" = ask ]; then
    ask "3. Which model should Ollama fetch? (gpt-oss:20b is 13.8 GB; $TESTED_NOTE; 'none' to skip)" "$MODEL"
    if [ "$REPLY" = none ]; then MODEL_DOWNLOAD=no; else MODEL=$REPLY; MODEL_DOWNLOAD=yes; fi
  fi
else
  note "No Ollama answers at $MODEL_SERVER. Ollama is the free program that runs a model on your own machine (ollama.com, MIT licence)."
  if [ "$MODEL_DOWNLOAD" = ask ]; then
    ask "3. Install Ollama now, from https://ollama.com/install.sh (about 1.7 GB)? yes/no" yes
    if [ "$REPLY" = yes ]; then
      INSTALL_OLLAMA=1
      ask "   Which model should it fetch afterwards? (gpt-oss:20b is 13.8 GB; $TESTED_NOTE; 'none' to skip)" "$MODEL"
      if [ "$REPLY" = none ]; then MODEL_DOWNLOAD=no; else MODEL=$REPLY; MODEL_DOWNLOAD=yes; fi
    else MODEL_DOWNLOAD=no; fi
  fi
fi
[ "$MODEL_UP" = 1 ] && INSTALL_OLLAMA=0
ask "4. Which folder may Fox read and write?" "${WORK:-$HOME_DIR/data/work}"; WORK=$REPLY
HAVE_CLIENT=0; { command -v claude >/dev/null 2>&1 || command -v codex >/dev/null 2>&1; } && HAVE_CLIENT=1
if [ "$CONNECT" = ask ]; then
  if [ "$HAVE_CLIENT" = 1 ]; then ask "5. Register the dungeonOS plugin with Claude Code / Codex on this machine? yes/no" yes; CONNECT=$REPLY; else CONNECT=no; fi
fi
if [ "$PORT_GIVEN" = 0 ] && ! systemctl is-active -q "$SERVICE" 2>/dev/null; then
  while ! port_free "$PORT"; do PORT=$((PORT + 1)); done
fi

NEED_APT=""
command -v psql >/dev/null 2>&1 && command -v pg_lsclusters >/dev/null 2>&1 || NEED_APT="$NEED_APT postgresql postgresql-client"
command -v docker >/dev/null 2>&1 || NEED_APT="$NEED_APT docker.io"
command -v curl >/dev/null 2>&1 || NEED_APT="$NEED_APT curl ca-certificates"
# Ollama's own installer unpacks with zstd, which a fresh Ubuntu does not have
[ "$INSTALL_OLLAMA" = 0 ] || command -v zstd >/dev/null 2>&1 || NEED_APT="$NEED_APT zstd"
ROOM_IMAGE="dungeonos-room:$VERSION"
HAVE_BASE=0; command -v docker >/dev/null 2>&1 && sudo docker image inspect python:3.12-slim >/dev/null 2>&1 && HAVE_BASE=1

say "What setup will fetch from the internet"
printf '   %-34s %-44s %s\n' "WHAT" "FROM" "SIZE"
[ -z "$NEED_APT" ] || printf '   %-34s %-44s %s\n' "Ubuntu packages:$NEED_APT" "Ubuntu archive (apt)" "about 150 to 450 MB"
[ "$HAVE_BASE" = 1 ] || printf '   %-34s %-44s %s\n' "room base image python:3.12-slim" "Docker Hub (docker.io/library/python)" "about 45 MB"
[ "$INSTALL_OLLAMA" = 0 ] || printf '   %-34s %-44s %s\n' "Ollama (model server)" "https://ollama.com/install.sh" "about 1.7 GB"
[ "$MODEL_DOWNLOAD" != yes ] || printf '   %-34s %-44s %s\n' "model $MODEL" "Ollama library (registry.ollama.ai)" "$(model_size "$MODEL")"
[ -n "$NEED_APT" ] || [ "$HAVE_BASE" = 0 ] || [ "$INSTALL_OLLAMA" = 1 ] || [ "$MODEL_DOWNLOAD" = yes ] || note "nothing: everything it needs is in the bundle or already here"
note "Python 3.14, its 53 packages, the engine and the modules are in the bundle; nothing else is fetched."
ask "Go ahead? yes/no" yes; [ "$REPLY" = yes ] || stop "nothing was changed"

if [ -n "$NEED_APT" ]; then
  say "Ubuntu packages:$NEED_APT"
  sudo DEBIAN_FRONTEND=noninteractive apt-get update -qq
  if [ "$DOCKER_NO_NETWORK" = 1 ] && [ ! -e /etc/docker/daemon.json ] && ! command -v docker >/dev/null 2>&1; then
    sudo mkdir -p /etc/docker
    echo '{"bridge": "none", "iptables": false, "ip6tables": false}' | sudo tee /etc/docker/daemon.json >/dev/null
    note "Docker will run without a bridge or firewall rules (/etc/docker/daemon.json)"
  fi
  # shellcheck disable=SC2086
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $NEED_APT >/dev/null
fi

say "Docker (sealed rooms)"
sudo systemctl enable -q --now docker
id -nG "$USER" | tr ' ' '\n' | grep -qx docker || { sudo usermod -aG docker "$USER"; note "added $USER to the docker group"; }
note "$(sudo docker --version)"

say "PostgreSQL (the job queue)"
sudo systemctl enable -q --now postgresql || true
online() { pg_lsclusters -h 2>/dev/null | awk '$4 ~ /online/ {print $3; exit}'; }
PGP=$(online)
if [ -z "$PGP" ]; then
  # the cluster did not come up: most often its port is taken (another PostgreSQL sharing this network)
  read -r PGV PGC _ <<<"$(pg_lsclusters -h | head -1)"
  [ -n "${PGV:-}" ] || stop "PostgreSQL is installed but has no cluster (pg_lsclusters is empty)"
  TRY=5433; while ! port_free "$TRY"; do TRY=$((TRY + 1)); done
  sudo pg_conftool "$PGV" "$PGC" set port "$TRY"
  sudo systemctl restart "postgresql@$PGV-$PGC"; sleep 2
  PGP=$(online); [ -n "$PGP" ] || stop "PostgreSQL did not start; see: sudo journalctl -u postgresql@$PGV-$PGC -n 30"
  note "port 5432 was taken, so this PostgreSQL listens on $PGP"
fi
export PGPORT=$PGP
sudo -u postgres psql -p "$PGP" -tAc "select 1 from pg_roles where rolname='$USER'" | grep -q 1 || sudo -u postgres createuser -p "$PGP" "$USER"
sudo -u postgres psql -p "$PGP" -tAc "select 1 from pg_database where datname='$DATABASE'" | grep -q 1 || sudo -u postgres createdb -p "$PGP" -O "$USER" "$DATABASE"
psql -d "$DATABASE" -tAc "select 1" >/dev/null || stop "cannot open the database $DATABASE as $USER"
psql -q -X -v ON_ERROR_STOP=1 -d "$DATABASE" -f "$HERE/config/conversation_archive.sql" >/dev/null || stop "the conversation archive table could not be created in $DATABASE"
note "database $DATABASE on port $PGP, owned by $USER; conversation archive ready"

say "Engine, kernel, modules and Python into $HOME_DIR"
WAS_ACTIVE=0; systemctl is-active -q "$SERVICE" 2>/dev/null && { WAS_ACTIVE=1; sudo systemctl stop "$SERVICE"; }
mkdir -p "$HOME_DIR/data"
if [ "$HERE" != "$HOME_DIR/app" ]; then
  rm -rf "$HOME_DIR/app.new"; mkdir "$HOME_DIR/app.new"
  ( cd "$HERE" && tar -cf - --exclude=./python --exclude=./wheels . ) | tar -xf - -C "$HOME_DIR/app.new"
  rm -rf "$HOME_DIR/app.old"; [ ! -d "$HOME_DIR/app" ] || mv "$HOME_DIR/app" "$HOME_DIR/app.old"
  mv "$HOME_DIR/app.new" "$HOME_DIR/app"; rm -rf "$HOME_DIR/app.old"
fi
PYTAR=$(ls "$HERE"/python/cpython-*.tar.gz)
if [ ! -x "$HOME_DIR/python/bin/python3" ] || [ "$(cat "$HOME_DIR/python/.from" 2>/dev/null)" != "$(basename "$PYTAR")" ]; then
  rm -rf "$HOME_DIR/python"; tar -xzf "$PYTAR" -C "$HOME_DIR"; basename "$PYTAR" > "$HOME_DIR/python/.from"
fi
LOCK_SUM=$(sha256sum "$HERE/wheels/requirements.lock" | cut -d' ' -f1)
if [ ! -x "$HOME_DIR/venv/bin/python" ] || [ "$(cat "$HOME_DIR/venv/.lock" 2>/dev/null)" != "$LOCK_SUM" ]; then
  rm -rf "$HOME_DIR/venv"; "$HOME_DIR/python/bin/python3" -m venv "$HOME_DIR/venv"
  "$HOME_DIR/venv/bin/pip" --disable-pip-version-check -q install --no-index --find-links "$HERE/wheels" --require-hashes -r "$HERE/wheels/requirements.lock"
  echo "$LOCK_SUM" > "$HOME_DIR/venv/.lock"
fi
note "$("$HOME_DIR/venv/bin/python" --version), $(ls "$HERE"/wheels/*.whl | wc -l) packages installed from the bundle, each checked against its sha256"
ln -sf "$HOME_DIR/app/bin/dungeonos" "$HOME_DIR/dungeonos"

say "Room image $ROOM_IMAGE"
if sudo docker image inspect "$ROOM_IMAGE" >/dev/null 2>&1; then note "already built"
else sudo docker build -q --network none -t "$ROOM_IMAGE" -f "$HOME_DIR/app/kernel/infra/docker/Dockerfile.room" "$HOME_DIR/app/kernel/infra/docker" >/dev/null \
  || sudo docker build -q -t "$ROOM_IMAGE" -f "$HOME_DIR/app/kernel/infra/docker/Dockerfile.room" "$HOME_DIR/app/kernel/infra/docker" >/dev/null
  note "built"; fi

say "Model server and model"
if [ "$INSTALL_OLLAMA" = 1 ]; then
  curl -fsSL https://ollama.com/install.sh | sh
  sudo mkdir -p /etc/systemd/system/ollama.service.d
  printf '[Service]\nEnvironment=OLLAMA_NUM_PARALLEL=2\nEnvironment=OLLAMA_HOST=127.0.0.1:11434\n' | sudo tee /etc/systemd/system/ollama.service.d/dungeonos.conf >/dev/null
  sudo systemctl daemon-reload; sudo systemctl enable -q --now ollama; sudo systemctl restart ollama
  for _ in $(seq 1 30); do curl -fsS -m 2 "$MODEL_SERVER/api/version" >/dev/null 2>&1 && break; sleep 1; done
  touch "$HOME_DIR/data/.ollama-installed-by-setup"
fi
if [ "$MODEL_DOWNLOAD" = yes ]; then
  note "fetching $MODEL ($(model_size "$MODEL")); this is the long step"
  OLLAMA_HOST=${MODEL_SERVER#http://} ollama pull "$MODEL"
fi
model_ready() { curl -fsS -m 8 "$MODEL_SERVER/api/tags" 2>/dev/null | grep -q "\"$MODEL\""; }
if [ -n "$MODEL_LINK" ]; then note "the link to $MODEL_LINK is made when the service starts"; MODEL_READY=later
elif model_ready; then note "$MODEL is ready at $MODEL_SERVER"; MODEL_READY=1
else note "WARNING: no model $MODEL at $MODEL_SERVER yet. The engine starts; model rooms and chat wait until it is there."; MODEL_READY=0; fi
[ "$INSTALL_OLLAMA" = 1 ] || note "this model server was here before setup; the modules are tested with it answering 2 requests at once (OLLAMA_NUM_PARALLEL=2)"

# The signed-in agent on this machine (Claude Code or Codex), when there is one: it plans for Pathfinder, answers
# the rooms of a path's making, and is player 2 for a room the local model was refused on twice. Its own sign-in is
# its own; no key is read or written. With none, Pathfinder plans in rooms on the local model. A setting afterwards.
find_agent() {  # find_agent claude|codex -> full path
  for c in "$1" "$1.exe"; do p=$(command -v "$c" 2>/dev/null) && [ -n "$p" ] && { echo "$p"; return 0; }; done; return 1
}
if [ -n "$AGENT_CMD_GIVEN" ]; then  # the program was named: which agent it is comes from --agent, else from its file name
  [ -x "$AGENT_CMD_GIVEN" ] || stop "--agent-command $AGENT_CMD_GIVEN is not a program that can be run"
  [ "$AGENT" != auto ] || case "$(basename "$AGENT_CMD_GIVEN")" in codex*) AGENT=codex;; *) AGENT=claude-code;; esac
  find_agent() { echo "$AGENT_CMD_GIVEN"; }
fi
case "$AGENT" in
  auto) if AGENT_CMD=$(find_agent claude); then AGENT=claude-code; elif AGENT_CMD=$(find_agent codex); then AGENT=codex; else AGENT=none; AGENT_CMD=; fi;;
  claude-code) AGENT_CMD=$(find_agent claude) || { note "WARNING: --agent claude-code, but no claude program was found; continuing without an agent"; AGENT=none; AGENT_CMD=; };;
  codex) AGENT_CMD=$(find_agent codex) || { note "WARNING: --agent codex, but no codex program was found; continuing without an agent"; AGENT=none; AGENT_CMD=; };;
  *) AGENT=none; AGENT_CMD=;;
esac
if [ "$AGENT" != none ]; then
  case "$AGENT_CMD" in
    *.exe) WIN=$(cd /mnt/c 2>/dev/null && cmd.exe /c "echo %LOCALAPPDATA%" 2>/dev/null | tr -d '\r' || true)
           AGENT_WORK=$([ -n "$WIN" ] && wslpath "$WIN" 2>/dev/null || echo "")
           [ -n "$AGENT_WORK" ] && [ -d "$AGENT_WORK" ] && AGENT_WORK="$AGENT_WORK/dungeonos-agent-work" || AGENT_WORK=;;
  esac
  while ! port_free "$BRIDGE_PORT"; do BRIDGE_PORT=$((BRIDGE_PORT + 1)); done
fi

say "Settings, service and start"
"$HOME_DIR/python/bin/python3" - "$HOME_DIR" "$PORT" "$SERVICE" "$DATABASE" "$PGP" "$MODEL_SERVER" "$MODEL" "$WORK" "$PATHFINDER" "$MODEL_LINK" "$STANDING" "$([ -n "$MODEL_LINK" ] && echo keep || think_for)" "$AGENT" "$AGENT_CMD" "$AGENT_WORK" "$BRIDGE_PORT" "$AGENT_GIVEN" <<'PY'
import json, sys
from pathlib import Path
home, port, service, database, pgport, server, model, work, pathfinder, link, standing, think, agent, agent_command, agent_work, bridge_port, agent_given = sys.argv[1:18]
path = Path(home) / 'settings.json'
settings = json.loads(path.read_text()) if path.is_file() else {}
first = not settings
settings.update(port=int(port), service=service, database=database, postgres_port=int(pgport))
if link:
    host, link_port = link.rsplit(':', 1)
    others = [m for m in settings.get('machines') or [] if m.get('name') != 'model-host']
    settings['machines'] = others + [{'name': 'model-host', 'address': host, 'roles': ['model'], 'via': 'tcp',
                                      'model_port': int(link_port), 'local_port': 11500, 'model_digest': ''}]
    settings['model_server'] = 'machine:model-host'
elif first or not str(settings.get('model_server', '')).startswith('machine:'):
    settings['model_server'] = server
settings['model'] = model
if think != 'keep':
    settings['model_think'] = think
if standing:
    settings['standing_rooms'] = int(standing)
settings['pathfinder'] = pathfinder
# an install made by an earlier build: its Pathfinder settings move to the ones this build was proven with
before_agent = 'agent' not in settings
if before_agent:
    for key in ('pathfinder_planner', 'request_bytes'):
        settings.pop(key, None)
# the agent is looked for on a first install; afterwards the setting is the person's, unless --agent was given
if before_agent or agent_given == '1':
    settings.update(agent=agent, agent_command=agent_command, agent_work=agent_work)
    if agent != 'none':
        settings['agent_bridge_port'] = int(bridge_port)
if first or work not in settings.get('work_folders', []):
    settings['work_folders'] = [work] + [w for w in settings.get('work_folders', []) if w != work]
path.write_text(json.dumps(settings, indent=1) + '\n')
PY
"$HOME_DIR/app/bin/dungeonos" apply --quiet
"$HOME_DIR/app/bin/dungeonos" start
URL="http://localhost:$PORT"
if [ "$MODEL_READY" = later ]; then
  MODEL_READY=0; for _ in $(seq 1 20); do model_ready && { MODEL_READY=1; break; }; sleep 1; done
  [ "$MODEL_READY" = 1 ] && note "$MODEL answers through the link" || note "WARNING: $MODEL does not answer through the link to $MODEL_LINK yet"
  if [ "$MODEL_READY" = 1 ]; then  # now that the model can be asked: thinking only if it has it
    WANT_THINK=$(think_for)
    "$HOME_DIR/python/bin/python3" - "$HOME_DIR/settings.json" "$WANT_THINK" <<'PY' && "$HOME_DIR/app/bin/dungeonos" apply --quiet && "$HOME_DIR/app/bin/dungeonos" start >/dev/null || true
import json, sys
path, think = sys.argv[1:3]
settings = json.load(open(path))
if settings.get('model_think', 'low') == think:
    sys.exit(1)
settings['model_think'] = think
json.dump(settings, open(path, 'w'), indent=1)
PY
  fi
fi

if [ "$TESTS" = 1 ] && [ "$MODEL_READY" = 1 ]; then
  say "Shipped modules: install, then one Test each on this machine's model (first run proves every gate; allow 10 to 20 minutes)"
  "$HOME_DIR/app/bin/dungeonos" modules || note "some modules did not pass their Test here; they stay installed and are not offered for normal use. See: dungeonos status"
else
  say "Shipped modules: installed without Tests"
  "$HOME_DIR/app/bin/dungeonos" modules --no-test || true
  note "run '$HOME_DIR/dungeonos modules' once the model is there: a module is offered for normal use only after its Test"
fi

if [ "$CONNECT" = yes ]; then say "Plugin for Claude Code / Codex"; "$HOME_DIR/app/bin/dungeonos" connect || true; fi

say "Done"
"$HOME_DIR/app/bin/dungeonos" status || true
cat <<EOF

   Agent on this machine:      $([ "$AGENT" = none ] && echo "none found. Pathfinder plans in rooms on the local model and there is no player 2. Install and sign in to Claude Code or Codex, then run setup again, or set \"agent\" in the settings." || echo "$AGENT ($AGENT_CMD). It plans for Pathfinder, answers the rooms of a path's making, and takes a room the local model was refused on twice; what such a room is shown goes to that agent. To keep everything on the local model: \"agent\": \"none\" in the settings.")
   From Claude Code or Codex:  the plugin "dungeon-os-local" (registered: $CONNECT). Ask for a job; the agent sends it through
                               the sealed rooms, a local model tries each room first, and the agent steps in where a room is refused.
                               To register it later or by hand: $HOME_DIR/dungeonos connect
   From the command line:      $HOME_DIR/dungeonos run "<your request>" --file <a file it should work from>
                               $HOME_DIR/dungeonos modules --list
   Control:                    $HOME_DIR/dungeonos start | stop | status | logs | modules | export | uninstall
   Settings (one file):        $HOME_DIR/settings.json   then: $HOME_DIR/dungeonos apply
   The engine listens on this machine only, at $URL
EOF
[ "$IS_WSL" = 0 ] || cat <<EOF
   Windows: Ubuntu must stay awake for the engine to run. Keep an Ubuntu window open, or use
            $HOME_DIR/app/windows/Start-DungeonOS.ps1 (see README.md, "Windows").
EOF
