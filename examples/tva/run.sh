#!/usr/bin/env bash
# Device side, in the folder install.sh made (with --data data-tva). Starts the Task Verification
# Agent once and checks data/clip.mp4 against the SOP in data/sop.txt, step by step, all on the
# device:
#   path    the clip by path: data/ is mounted at /media and allowed (allowed_media_roots)
#   inline  the same clip sent inline (base64); needs max_request_body_bytes above the 2 MiB default
#   bash examples/tva/run.sh              both
#   bash examples/tva/run.sh path         one of them
# UTIL=0.7 sets gpu_memory_utilization for this container instead of the image's value (needs an
# image whose blueprint exposes it).
# The model stays loaded afterwards; a rerun reuses it (RESTART=1 starts it again).
set -u
[ -f env.sh ] || { echo "run from the folder with env.sh (cd ~/edge-<key>-<you>)"; exit 1; }
. ./env.sh
TESTS=${*:-path inline}
WAIT_READY=${WAIT_READY:-3600}     # loading ~37 GB of weights takes minutes, much longer the first time
C=$NAME-tva
URL=http://localhost:$HTTP_PORT
REF=(); [ -f data/reference.json ] && REF=(--reference data/reference.json)
want() { case " $TESTS " in *" $1 "*) return 0 ;; esac; return 1; }

if [ "${RESTART:-0}" = 1 ] || [ "$(docker inspect -f '{{.State.Running}}' $C 2>/dev/null)" != true ]; then
  cat > tva.yaml <<Y
blueprint: $BP
connectors:
  sink:
    protocols: [atai-direct-query, atai-records]
  source:
    protocols: [atai-direct-query, atai-records]
    allowed_media_roots: [/media]
    max_request_body_bytes: 67108864
    budget_ms: 1800000
Y
  [ -n "${UTIL:-}" ] && echo "values: {gpu_memory_utilization: $UTIL}" >> tva.yaml
  docker rm -f $C >/dev/null 2>&1
  docker run -d --name $C $GPU -p $ADMIN_PORT:9091 -p $HTTP_PORT:9093 \
    -v "$PWD/tva.yaml:/app/config.yaml:ro" -v "$PWD/data:/media:ro" \
    -e AGENT_ASSET_KEY="$KEY" "agent-delivery:$PKG" >/dev/null || exit 1
fi
curl -sf --max-time 5 localhost:$ADMIN_PORT/readyz >/dev/null || echo "loading the model (up to ${WAIT_READY}s; Ctrl-C leaves it loading, and a rerun picks it up)"
t0=$SECONDS
until curl -sf --max-time 5 localhost:$ADMIN_PORT/readyz >/dev/null; do
  if [ $((SECONDS - t0)) -ge "$WAIT_READY" ] || [ "$(docker inspect -f '{{.State.Running}}' $C 2>/dev/null)" != true ] \
     || docker logs $C 2>&1 | grep -q 'autostart step failed'; then
    echo "not ready after $((SECONDS - t0))s:"; docker logs $C 2>&1 | grep -E 'ERROR|failed' | tail -3; exit 1
  fi
  sleep 5
done
echo "ready after $((SECONDS - t0))s"

ask() { printf '\n== %s\n' "$1"; shift; $PY clients/video_query.py --url $URL "${REF[@]+"${REF[@]}"}" "$@"; }
want path   && ask "clip.mp4 by path" --video /media/clip.mp4 --sop data/sop.txt --out verdict-path.json
want inline && ask "clip.mp4, inline base64" --video data/clip.mp4 --inline --sop data/sop.txt --out verdict-inline.json
echo; echo "the model stays loaded: docker rm -f $C to stop it"
