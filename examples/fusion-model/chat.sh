#!/usr/bin/env bash
# Device side, in the folder install.sh made (with --data data-fusion). Starts the Fusion model once
# and asks it four things, all on the device:
#   text    a text-only question
#   image   one frame of the clip, sent inline (base64)
#   video   the clip by path: data/ is mounted at /media and allowed (allowed_media_roots)
#   inline  the same clip sent inline (base64); needs max_request_body_bytes above the 2 MiB default
#   bash examples/fusion-model/chat.sh                 all four
#   bash examples/fusion-model/chat.sh text video      some of them
# The model stays loaded afterwards; a rerun reuses it (RESTART=1 starts it again).
# UTIL=0.75 sets gpu_memory_utilization for this container instead of the image's value (on a DGX
# Spark: 0.75; a Jetson Thor runs the image's 0.7).
set -u
[ -f env.sh ] || { echo "run from the folder with env.sh (cd ~/edge-<key>-<you>)"; exit 1; }
. ./env.sh
TESTS=${*:-text image video inline}
WAIT_READY=${WAIT_READY:-3600}     # minutes on a Spark; the Thor's first load took over 30
C=$NAME-fusion
URL=http://localhost:$HTTP_PORT
want() { case " $TESTS " in *" $1 "*) return 0 ;; esac; return 1; }

if [ "${RESTART:-0}" = 1 ] || [ "$(docker inspect -f '{{.State.Running}}' $C 2>/dev/null)" != true ]; then
  cat > fusion.yaml <<Y
blueprint: $BP
connectors:
  source:
    allowed_media_roots: [/media]
    max_request_body_bytes: 67108864
    budget_ms: 600000
Y
  [ -n "${UTIL:-}" ] && echo "values: {gpu_memory_utilization: $UTIL}" >> fusion.yaml
  docker rm -f $C >/dev/null 2>&1
  docker run -d --name $C $GPU -p $ADMIN_PORT:9091 -p $HTTP_PORT:9093 \
    -v "$PWD/fusion.yaml:/app/config.yaml:ro" -v "$PWD/data:/media:ro" \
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
command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=memory.used --format=csv,noheader 2>/dev/null | sed 's/^/GPU memory used: /'

ask() { printf '\n== %s\n' "$1"; shift; $PY clients/chat.py --url $URL "$@"; }
want text   && ask "text" "In two sentences, why run a model on an edge device instead of in the cloud?"
want image  && ask "image (frame.jpg, inline)" --image data/frame.jpg --inline "Describe what you see in this image."
want video  && ask "video (clip.mp4 by path)" --video /media/clip.mp4 "List the steps the person performs in this video, in order."
want inline && ask "video (clip.mp4, inline base64)" --video data/clip.mp4 --inline "List the steps the person performs in this video, in order."
echo; echo "the model stays loaded: docker rm -f $C to stop it"
