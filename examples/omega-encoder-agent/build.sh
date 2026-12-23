#!/usr/bin/env bash
# Laptop, repo folder. Steps 2 and 3 of the README for one agent, in one environment: register an
# edge copy of a blueprint (--transport http-minimal: one image, the transport chosen at run time),
# then build one package per flavor. Records it all in packages.<env>.<key>.env; the private keys
# stay in the delivery-<env>-<key>-<flavor> folders (back them up: nothing else opens the images).
#
# The Omega Encoder Agent, from the platform's canonical blueprint:
#   bash examples/omega-encoder-agent/build.sh --env prod \
#     --source-key omega-embeddings --key omega-encoder-agent-http-minimal  cpu gpu
#
#   --source blp_…        the blueprint to copy (README step 1): a canonical one, a quickstart's copy,
#                         or your own fitted on your data. Ids differ per environment.
#   --source-key KEY      or a canonical platform blueprint by key (omega-embeddings): the same in
#                         every environment
#   --key NAME            the edge copy's blueprint_key; names its package file, key folders and
#                         the blueprint path inside the image (agents/<key>/blueprint.yaml)
#   --agent NAME          which agent, for its project "Edge Package - <NAME>" (found, or created on
#                         first use): Omega Encoder, Anomaly Discovery, Newton Fusion, Manual
#                         Generation, Task Verification. Guessed from --key (omega-…, ad-…,
#                         newton-fusion-…, mga-…, tva-…) when not given
#   --project prj_…       or put the copy in a project of your choice instead
#   --transport T         http-minimal (default: one image for file, http, websocket and MQTT, for
#                         the sensor agents) or http (the video and chat agents: Fusion, TVA, MGA)
#   --key-file FILE       your own age key file (from age-keygen) instead of a new key per build:
#                         only its public half goes to the platform; the file is copied into the
#                         delivery folder as asset-key.txt, where install.sh looks for it
#   --set NAME=VALUE      a blueprint value baked in as the image's default, repeatable; e.g.
#                         --set output_embeddings=true (an Anomaly Discovery Agent's embeddings).
#                         Values can still be overridden per container at run time (values:)
#   cpu | gpu             wolfi (MacBook, Raspberry Pi 5) | wolfi-cuda (DGX Spark and Jetson Thor: one image,
#                         its GPU kernels compiled on the device). spark and thor still work, as gpu
. "$(dirname "$0")/laptop.sh" "$@"
PROJECT=""; AGENT=""; SOURCE=""; SOURCE_KEY=""; KEY=""; TRANSPORT=http-minimal; FLAVORS=(); SETS=(); FAILED=(); KEY_FILE=""
while [ $# -gt 0 ]; do
  case $1 in
    --project) PROJECT=${2:?--project needs a value}; shift 2 ;;
    --agent) AGENT=${2:?--agent needs a value}; shift 2 ;;
    --source) SOURCE=${2:?--source needs a value}; shift 2 ;;
    --source-key) SOURCE_KEY=${2:?--source-key needs a value}; shift 2 ;;
    --key) KEY=${2:?--key needs a value}; shift 2 ;;
    --transport) TRANSPORT=${2:?--transport needs a value}; shift 2 ;;
    --key-file) KEY_FILE=${2:?--key-file needs a file}; shift 2 ;;
    --set) SETS+=(--set "${2:?--set needs NAME=VALUE}"); shift 2 ;;
    *) FLAVORS+=("$1"); shift ;;
  esac
done
[ -n "$KEY" ] || { echo "say the edge copy's name: --key <name>"; exit 1; }
[ ${#FLAVORS[@]} -gt 0 ] || { echo "name the flavors to build: cpu gpu"; exit 1; }
RECIP=()
if [ -n "$KEY_FILE" ]; then
  grep -q '^AGE-SECRET-KEY-' "$KEY_FILE" 2>/dev/null || { echo "$KEY_FILE is not an age key file (make one with: age-keygen -o $KEY_FILE)"; exit 1; }
  RECIP=(--recipient "$(age-keygen -y "$KEY_FILE")") || exit 1
  echo "key: ${RECIP[1]} (from $KEY_FILE)"
fi
PACKAGES=packages.$ENV_NAME.$KEY.env
touch "$PACKAGES"; . "./$PACKAGES"

if [ -z "${BLUEPRINT:-}" ]; then
  [ -n "$SOURCE$SOURCE_KEY" ] || { echo "say which blueprint to copy: --source blp_… (or --source-key omega-embeddings)"; exit 1; }
  if [ -z "$PROJECT" ]; then
    if [ -z "$AGENT" ]; then
      case $KEY in
        omega-*) AGENT="Omega Encoder" ;;           ad-*) AGENT="Anomaly Discovery" ;;
        newton-fusion-*|fusion-*) AGENT="Newton Fusion" ;;
        mga-*) AGENT="Manual Generation" ;;         tva-*) AGENT="Task Verification" ;;
        od-*) AGENT="Label-Free Anomaly Discovery" ;;
        *) echo "which agent is $KEY? --agent \"Omega Encoder\" (or --project prj_…)"; exit 1 ;;
      esac
    fi
    PROJECT=$(python3 edge_project.py "$AGENT") || exit 1
    echo "project: Edge Package - $AGENT ($PROJECT)"
  fi
  if [ -n "$SOURCE" ]; then FROM=(--source "$SOURCE"); else FROM=(--source-key "$SOURCE_KEY"); fi
  BLUEPRINT=$(python3 make_edge_blueprint.py "${FROM[@]}" --key "$KEY" --transport "$TRANSPORT" --project "$PROJECT" "${SETS[@]+"${SETS[@]}"}" \
    | tee /dev/stderr | grep -oE 'registered blp_[a-z0-9]+' | cut -d' ' -f2)
  [ -n "$BLUEPRINT" ] || { echo "registering the blueprint failed (see above)"; exit 1; }
  # The built window: the blueprint's window_size value (the route scripts' case a).
  WINDOW=$(python3 - "$BLUEPRINT" <<'PY'
import os, sys, requests
base = os.environ["ATAI_API_ENDPOINT"].removesuffix("/api")
d = requests.get(f"{base}/api/agents/blueprints/{sys.argv[1]}", timeout=60,
                 headers={"Authorization": "Bearer " + os.environ["ATAI_API_KEY"]}).json()
v = (d["document"].get("values") or {})
print(v.get("window_size") or "", v.get("step_size") or v.get("window_size") or "")
PY
)
  printf 'BLUEPRINT=%s\nKEY=%s\nBUILT_WINDOW=%s\nBUILT_STEP=%s\n' "$BLUEPRINT" "$KEY" ${WINDOW:-"" ""} >> "$PACKAGES"
fi
echo "blueprint: $BLUEPRINT ($KEY)"

for F in "${FLAVORS[@]}"; do
  case $F in
    cpu) FL=wolfi ;;
    gpu) FL=wolfi-cuda ;;
    spark|thor) echo "$F: one GPU image now serves the DGX Spark and the Jetson Thor; building gpu"; F=gpu; FL=wolfi-cuda ;;
    *) echo "unknown flavor $F (cpu or gpu)"; exit 1 ;;
  esac
  OUT=delivery-$ENV_NAME-$KEY-$F
  if grep -q "^PKG_$F=" "$PACKAGES"; then echo "$F: already built ($(grep "^PKG_$F=" "$PACKAGES")), skipping"; continue; fi
  echo; echo "== $F ($FL)"
  set +e
  LOG=$(python3 -u build_edge_image.py --blueprint "$BLUEPRINT" --arch arm64 --flavor "$FL" ${RECIP[@]+"${RECIP[@]}"} \
        --name "$KEY-$F" --out "./$OUT" --no-download --poll-seconds 15 --timeout-minutes "${BUILD_TIMEOUT_MINUTES:-90}" 2>&1 | tee /dev/stderr)
  set -e
  PKG=$(echo "$LOG" | grep -oE 'ready: pkg_[a-z0-9]+' | cut -d' ' -f2)
  if [ -z "$PKG" ]; then
    echo "$LOG" | grep -q ' 501' && echo "edge builds ($FL) are not available on this deployment: contact Archetype AI support"
    # build_edge_image.py made a key before the platform refused: it opens nothing, so drop it
    grep -q '^created pkg_' <<< "$LOG" || rm -rf "./$OUT"
    echo "$F: no package (see above)"; FAILED+=("$F"); continue
  fi
  [ -n "$KEY_FILE" ] && install -m 600 "$KEY_FILE" "./$OUT/asset-key.txt"   # where install.sh looks
  printf 'PKG_%s=%s\nOUT_%s=%s\n' "$F" "$PKG" "$F" "$OUT" >> "$PACKAGES"
done
echo; echo "$PACKAGES:"; cat "$PACKAGES"
[ ${#FAILED[@]} -eq 0 ] || { echo; echo "not built: ${FAILED[*]}"; exit 1; }
