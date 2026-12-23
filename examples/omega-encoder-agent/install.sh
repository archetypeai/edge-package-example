#!/usr/bin/env bash
# Laptop, repo folder. README step 4 for one device: download the agent's image on the laptop (only
# the laptop talks to the platform), copy it with its key, the data, the clients and these scripts
# to the device, write env.sh there, and load the image.
#
# The Omega Encoder Agent, per device (replace the key, data and addresses with yours):
#   K=omega-encoder-agent-http-minimal
#   bash examples/omega-encoder-agent/install.sh --env prod --key $K \
#     --data data-omega-encoder/input.csv mac
#   bash examples/omega-encoder-agent/install.sh --env prod --key $K \
#     --data data-omega-encoder/input.csv pi    user@my-pi
#   bash examples/omega-encoder-agent/install.sh --env prod --key $K \
#     --data data-omega-encoder/input.csv spark user@my-spark
#   bash examples/omega-encoder-agent/install.sh --env prod --key $K \
#     --data data-omega-encoder/input.csv thor  user@my-thor
#
#   --key NAME        the agent, as given to build.sh --key
#   --data FILE       the CSV to run it on (default: an AURSAD operation, or a synthetic one);
#                     or a folder, copied as the device's data/ (data-fusion: the Fusion model's
#                     clip and frame; data-mga: MGA's procedure video and the platform's manual;
#                     data-tva: TVA's clip, its SOP and the platform's verdict)
#   --port-base N     the device's ports: admin N, websocket N+1, http N+2 (default 9091)
#   --flavor cpu      install the CPU image instead of the device's GPU one (any arm64 device runs
#                     it); pair it with --as, e.g. --as <you>-cpu, to keep both side by side.
#                     A Spark and a Thor otherwise install the one GPU image (build.sh ... gpu)
#   --as NAME         your name on a shared device (default: your login); folder ~/edge-<key>-<you>,
#                     containers edge-<you>-…, so people sharing a device don't collide
#   --background      run detached (nohup, and caffeinate on a Mac so it doesn't sleep), logging to
#                     logs-install/; for a big image (Fusion, TVA, MGA: 39 GB). Needs SSH key login.
#                     An interrupted download or copy resumes: run the same command again
#   --device-download the device downloads the image itself instead of the laptop copying it over:
#                     faster when the laptop's connection is slow. The laptop asks the platform for
#                     a 20-minute link to the image and passes only that to the device (never the
#                     API key); the device resumes with a fresh link until done, then checks the sha256
for a in "$@"; do
  if [ "$a" = --background ]; then
    ARGS=(); for b in "$@"; do [ "$b" = --background ] || ARGS+=("$b"); done
    mkdir -p logs-install; LOG=logs-install/install-$(date +%Y%m%d-%H%M%S)-$$.log
    KEEP=(); command -v caffeinate >/dev/null && KEEP=(caffeinate -i)
    nohup "${KEEP[@]+"${KEEP[@]}"}" bash "$0" "${ARGS[@]}" > "$LOG" 2>&1 < /dev/null &
    echo "running in the background (pid $!); follow it with:  tail -f $LOG"
    exit 0
  fi
done
. "$(dirname "$0")/laptop.sh" "$@"
PORT_BASE=9091; ME=${EDGE_USER:-$(whoami)}; KEY=""; DATA_IN=""; POS=(); DEVICE_DL=0; FLAV_IN=""
while [ $# -gt 0 ]; do
  case $1 in
    --device-download) DEVICE_DL=1; shift ;;
    --port-base) PORT_BASE=${2:?--port-base needs a value}; shift 2 ;;
    --as) ME=${2:?--as needs a value}; shift 2 ;;
    --key) KEY=${2:?--key needs a value}; shift 2 ;;
    --flavor) FLAV_IN=${2:?--flavor needs cpu or gpu}; shift 2 ;;
    --data) DATA_IN=${2:?--data needs a value}; shift 2 ;;
    *) POS+=("$1"); shift ;;
  esac
done
[ -n "$KEY" ] || { echo "say which agent: --key <name> (as given to build.sh)"; exit 1; }
DEV=${POS[0]:-}; H=${POS[1]:-local}
case $DEV in
  mac) FLAV=cpu; GPU=""; H=local ;;
  pi) FLAV=cpu; GPU="" ;;
  spark) FLAV=gpu; GPU="--gpus all" ;;
  thor) FLAV=gpu; GPU="--runtime nvidia -e NVIDIA_VISIBLE_DEVICES=all" ;;   # JetPack refuses --gpus
  *) echo "say the device: mac | pi | spark | thor"; exit 1 ;;
esac
# --flavor cpu: the CPU image on any arm64 device, a Spark or Thor included (no GPU flags)
case $FLAV_IN in
  "") ;;
  cpu) FLAV=cpu; GPU="" ;;
  gpu) [ "$FLAV" = gpu ] || { echo "the gpu image needs a spark or thor"; exit 1; } ;;
  *) echo "--flavor cpu | gpu"; exit 1 ;;
esac
[ "$H" != local ] || [ "$DEV" = mac ] || { echo "give the device's SSH address: install.sh --env $ENV_NAME $DEV user@host"; exit 1; }
PACKAGES=packages.$ENV_NAME.$KEY.env
[ -f "$PACKAGES" ] || { echo "no $PACKAGES: build first (build.sh --env $ENV_NAME --source blp_… --key $KEY $FLAV)"; exit 1; }
. "./$PACKAGES"
PKG=$(eval echo "\${PKG_$FLAV:-}"); OUT=$(eval echo "\${OUT_$FLAV:-}")
# a build from before the one GPU image recorded it per device (PKG_spark, PKG_thor)
if [ -z "$PKG" ] && [ "$FLAV" = gpu ]; then PKG=$(eval echo "\${PKG_$DEV:-}"); OUT=$(eval echo "\${OUT_$DEV:-}"); fi
[ -n "$PKG" ] || { echo "no $FLAV package in $PACKAGES: build.sh --env $ENV_NAME --key $KEY $FLAV"; exit 1; }
[ -f "$OUT/asset-key.txt" ] || { echo "no key in $OUT for $PKG"; exit 1; }
DIR=edge-$KEY-$ME

if [ -n "$DATA_IN" ]; then
  [ -e "$DATA_IN" ] || { echo "no such file: $DATA_IN"; exit 1; }
  DATA=$DATA_IN
else
  DATA=data-omega-encoder/input.csv
  if [ ! -f "$DATA" ]; then
    Q=../omega-encoder-example-aursad-quickstart/data/roles/library/library_0002.csv
    mkdir -p data-omega-encoder
    if [ -f "$Q" ]; then cp "$Q" "$DATA"; echo "input: AURSAD operation library_0002 from the quickstart"
    else python3 clients/sample_csv.py omega "$DATA"; echo "input: synthetic (no AURSAD quickstart next to this repo)"; fi
  fi
fi

ENVSH=$(cat <<E
PKG=$PKG
GPU="$GPU"
BP=agents/$KEY/blueprint.yaml
BUILT_WINDOW=${BUILT_WINDOW:-}
BUILT_STEP=${BUILT_STEP:-}
WINDOWS="${WINDOWS:-256 512}"
KEY="\$(grep AGE-SECRET-KEY delivery/asset-key.txt)"
PY=.venv/bin/python
NAME=edge-$ME
ADMIN_PORT=$PORT_BASE
WS_PORT=$((PORT_BASE + 1))
HTTP_PORT=$((PORT_BASE + 2))
E
)
echo "device: $DEV ($H), $KEY package $PKG, folder ~/$DIR, ports $PORT_BASE-$((PORT_BASE + 2)), data $DATA"

if [ "$H" = local ]; then
  python3 build_edge_image.py --package-id "$PKG" --out "$OUT"                  # download, check, docker load
  mkdir -p ~/$DIR/delivery ~/$DIR/data && chmod 700 ~/$DIR/delivery
  cp "$OUT/asset-key.txt" ~/$DIR/delivery/
  if [ -d "$DATA" ]; then cp -R "$DATA"/. ~/$DIR/data/; else cp "$DATA" ~/$DIR/data/input.csv; fi
  cp -R clients examples requirements.txt ~/$DIR/
  echo "$ENVSH" > ~/$DIR/env.sh
  (cd ~/$DIR && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt)
else
  ssh "$H" "mkdir -p ~/$DIR/delivery ~/$DIR/data && chmod 700 ~/$DIR/delivery"
  if [ $DEVICE_DL = 1 ]; then
    # Each round: a fresh link from the laptop, sent on stdin (not the command line, which others on
    # the device can see); curl resumes the .part file and stops before the link expires.
    for try in $(seq 1 60); do
      LINK=$(python3 build_edge_image.py --package-id "$PKG" --out "$OUT" --link) || { sleep 60; continue; }
      read -r TAR SUM BYTES <<<"$(echo "$LINK" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["filename"], d["sha256"], d["num_bytes"])')"
      # An incomplete $TAR (a stopped copy) becomes the .part to resume; the sha256 check catches a bad one.
      HAVE=$(ssh "$H" "cd ~/$DIR/delivery && if [ -f $TAR ] && [ \$(stat -c %s $TAR) != $BYTES ]; then mv $TAR $TAR.part; fi; \
        if [ -f $TAR ]; then stat -c %s $TAR; else stat -c %s $TAR.part 2>/dev/null || echo 0; fi") || { sleep 60; continue; }
      if [ "$HAVE" = "$BYTES" ]; then ssh "$H" "cd ~/$DIR/delivery && { [ -f $TAR ] || mv $TAR.part $TAR; }"; break; fi
      echo "$(date +%H:%M) the device downloads $TAR, at $((HAVE / 1000000)) of $((BYTES / 1000000)) MB"
      echo "$LINK" | python3 -c 'import json,sys; print("url = \"%s\"" % json.load(sys.stdin)["url"])' | \
        ssh "$H" "cd ~/$DIR/delivery && curl -f -C - --max-time 1080 --speed-time 120 --speed-limit 100000 -o $TAR.part -K - 2>&1 | stdbuf -oL tr '\r' '\n' | awk 'NR % 20 == 0 { print; fflush() }'"
      [ $try = 60 ] && { echo "the device's download did not finish; run the same command again to resume"; exit 1; }
    done
    scp -q "$OUT/asset-key.txt" "$H:$DIR/delivery/asset-key.txt"   # always replace: a reused folder may hold an older key
  else
    python3 build_edge_image.py --package-id "$PKG" --out "$OUT" --skip-verify    # download and check the sha256
    # A 39 GB copy can stall on a slow link: give up on a stall after 2 min, then resume where it
    # stopped (--append keeps the bytes already there; the device checks the sha256 below). macOS
    # ships openrsync, which has --append but not --append-verify. Keeps trying for at least
    # 30 min, so a dropped connection can come back.
    for try in $(seq 1 30); do
      rsync -P --append --timeout=120 "$OUT"/*.tar "$H:$DIR/delivery/" && break
      [ $try = 30 ] && { echo "copying to $H failed 30 times; run the same command again to resume"; exit 1; }
      echo "copy interrupted at $(date +%H:%M); resuming in 60 s (try $((try + 1)) of 30)"; sleep 60
    done
    # the key on its own, never with --append: it is always the same size, so --append would keep
    # an older key left in a reused folder, and the image would not open
    scp -q "$OUT/asset-key.txt" "$H:$DIR/delivery/asset-key.txt"
    TAR=$(basename "$OUT"/*-$PKG.tar); SUM=$(shasum -a 256 "$OUT/$TAR" | cut -d' ' -f1)
  fi
  if [ -d "$DATA" ]; then rsync -rP "$DATA"/ "$H:$DIR/data/"; else rsync -P "$DATA" "$H:$DIR/data/input.csv"; fi
  rsync -rP --exclude __pycache__ clients examples requirements.txt "$H:$DIR/"
  echo "$ENVSH" | ssh "$H" "cat > ~/$DIR/env.sh"
  ssh "$H" "cd ~/$DIR && echo '$SUM  delivery/$TAR' | sha256sum -c && docker load -i delivery/$TAR && \
    { python3 -m venv .venv || { echo 'needs python3-venv: sudo apt install -y python3-venv'; exit 1; }; } && \
    .venv/bin/pip install -q -r requirements.txt" || { echo "loading on $H failed"; exit 1; }
fi
case $KEY in
  mga-*) RUN="bash examples/mga/run.sh" ;;
  tva-*) RUN="bash examples/tva/run.sh" ;;
  od-*) RUN="bash examples/label-free-anomaly-discovery-agent/run.sh" ;;
  *) if [ -d "$DATA" ]; then RUN="bash examples/fusion-model/chat.sh"; else RUN="bash examples/omega-encoder-agent/http.sh (or file, websocket, mqtt)"; fi ;;
esac
echo; echo "ready. On the device: cd ~/$DIR && $RUN"
