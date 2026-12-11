# Sourced by the route scripts (device side). Run them from the folder install.sh made, which holds
# env.sh (PKG GPU BP KEY PY NAME ADMIN_PORT WS_PORT HTTP_PORT), data/input.csv and clients/.
#   bash examples/omega-encoder-agent/<route>.sh          case a: the blueprint as built
#   bash examples/omega-encoder-agent/<route>.sh all      a b c d: also other windows and sessions
#   bash examples/omega-encoder-agent/<route>.sh b c      some cases
set -u
[ -f env.sh ] || { echo "run from the folder with env.sh (cd ~/edge-<key>-<you>)"; exit 1; }
. ./env.sh
NAME=${NAME:-omega}; ADMIN_PORT=${ADMIN_PORT:-9091}; WS_PORT=${WS_PORT:-9092}; HTTP_PORT=${HTTP_PORT:-9093}
# how long to wait for results before giving up: longer on a GPU, where a new container compiles
# its GPU kernels on the first window (minutes on a Jetson Thor)
WAIT_MAX=${WAIT_MAX:-$([ -n "${GPU:-}" ] && echo 900 || echo 300)}
CASES=${*:-a}; [ "$CASES" = all ] && CASES="a b c d"
# Extra blueprint values for every container, e.g. EXTRA_VALUES="output_embeddings: false" (per
# container only: a session can change the window, not every value).
EXTRA_VALUES=${EXTRA_VALUES:-}
XV=${EXTRA_VALUES:+, $EXTRA_VALUES}
# the values: line for window W, step S. The built window is left out: a fitted detector refuses any
# window_size / step_size value, even its own, because its model depends on them.
vals() {
  if [ "$1" = "$BUILT_WINDOW" ] && [ "$2" = "$BUILT_STEP" ]; then
    [ -n "${EXTRA_VALUES:-}" ] && echo "values: {$EXTRA_VALUES}"
  else
    echo "values: {window_size: $1, step_size: $2$XV}"
  fi
  return 0
}

# The windows: the agent's built one (case a) and two to try (cases b, c, d), and what each gives
# for this data: windows = (rows - window) / step + 1.
ROWS=$(( $(wc -l < data/input.csv) - 1 ))
BUILT_WINDOW=${BUILT_WINDOW:-1024}; BUILT_STEP=${BUILT_STEP:-$BUILT_WINDOW}
set -- ${WINDOWS:-256 512}; W1=$1; W2=${2:-$1}
nwin() { local w=$1 s=${2:-$1}; [ "$ROWS" -ge "$w" ] && echo $(( (ROWS - w) / s + 1 )) || echo 0; }
echo "data: $ROWS rows; built window $BUILT_WINDOW (step $BUILT_STEP); cases: $CASES"
echo "  (a = the blueprint as built, the default; 'all' adds b, c, d: other windows ($W1, $W2) and"
echo "   sessions. Use 'all' only for an agent that takes any window, like the Omega Encoder Agent.)"

want() { case " $CASES " in *" $1 "*) return 0 ;; esac; return 1; }
case_() { printf '\n== %s\n' "$*"; }
expect() { printf '   expect %-12s got %s\n' "$1" "$2"; }

# On a GPU device, keep the GPU kernels a container compiles in ~/.cubecl-cache and reuse them: a
# new container is ready in ~20 s instead of ~5 min on a Jetson Thor (the first start fills it).
# The container runs as your user so it can write there. KERNEL_CACHE=0 turns it off.
KC=()
if [ -n "${GPU:-}" ] && [ "${KERNEL_CACHE:-1}" != 0 ]; then
  mkdir -p "$HOME/.cubecl-cache"
  KC=(--user "$(id -u):$(id -g)" -e HOME=/cache -v "$HOME/.cubecl-cache:/cache")
fi

run_agent() {  # container, config file, extra docker args...
  local name=$1 cfg=$2; shift 2
  docker rm -f "$name" >/dev/null 2>&1
  docker run -d --name "$name" $GPU ${KC[@]+"${KC[@]}"} "$@" \
    -v "$PWD/$cfg:/app/config.yaml:ro" \
    -e AGENT_ASSET_KEY="$KEY" \
    "agent-delivery:$PKG" >/dev/null
}

# Poll until a check command prints "ok", up to WAIT_MAX seconds; prints how long it took.
wait_until() {
  local t0=$SECONDS
  while [ $((SECONDS - t0)) -lt "$WAIT_MAX" ]; do
    [ "$("$@")" = ok ] && { echo "   (results after $((SECONDS - t0))s)"; return 0; }
    sleep 2
  done
  echo "   gave up after ${WAIT_MAX}s (raise WAIT_MAX on a slow device)"; return 1
}

wait_ready() {
  for _ in $(seq 90); do curl -sf --max-time 5 "localhost:$ADMIN_PORT/readyz" >/dev/null && return 0; sleep 1; done
  echo "   not ready on :$ADMIN_PORT"; return 1
}

open_session() {  # window, step, [variant] -> prints the session id
  local body="{\"values\": {\"window_size\": $1, \"step_size\": $2}${3:+, \"variant\": \"$3\"}}"
  local agent
  agent=$(curl -s "localhost:$ADMIN_PORT/agents/instances" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  curl -s -X POST "localhost:$ADMIN_PORT/agents/instances/$agent/sessions" \
    -H 'Content-Type: application/json' -d "$body" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])'
}
