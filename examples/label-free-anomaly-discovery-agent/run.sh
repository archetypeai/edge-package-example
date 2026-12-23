#!/usr/bin/env bash
# Device side, in the folder install.sh made (with --data data-od). Runs the Label-Free Anomaly
# Discovery Agent once over data/input.csv, all on the device: it reads the whole file, fits its
# outlier detector on that file's own windows, scores every window and writes data/output.jsonl.
# With data/reference.csv (the platform's result for the same file) it compares the two.
#   bash examples/label-free-anomaly-discovery-agent/run.sh
# The container keeps running after the output is written, so this script waits for the run to
# finish, then removes it.
set -u
[ -f env.sh ] || { echo "run from the folder with env.sh (cd ~/edge-<key>-<you>)"; exit 1; }
. ./env.sh
C=$NAME-od
WAIT_MAX=${WAIT_MAX:-1800}
KC=()   # on a GPU device, keep the compiled GPU kernels between containers (KERNEL_CACHE=0: off)
if [ -n "${GPU:-}" ] && [ "${KERNEL_CACHE:-1}" != 0 ]; then
  mkdir -p "$HOME/.cubecl-cache"; KC=(-e HOME=/cache -v "$HOME/.cubecl-cache:/cache")
fi

rm -f data/output.jsonl
printf 'blueprint: %s\n' "$BP" > od.yaml
docker rm -f $C >/dev/null 2>&1
docker run -d --name $C $GPU --user "$(id -u):$(id -g)" ${KC[@]+"${KC[@]}"} \
  -v "$PWD/od.yaml:/app/config.yaml:ro" -v "$PWD/data:/data" \
  -e AGENT_ASSET_KEY="$KEY" "agent-delivery:$PKG" >/dev/null || exit 1

echo "reading data/input.csv ($(($(wc -l < data/input.csv) - 1)) rows; up to ${WAIT_MAX}s)"
t0=$SECONDS
until docker logs $C 2>&1 | grep -q 'agent graph completed'; do
  if [ $((SECONDS - t0)) -ge "$WAIT_MAX" ] || [ "$(docker inspect -f '{{.State.Running}}' $C 2>/dev/null)" != true ] \
     || docker logs $C 2>&1 | grep -qE 'autostart step failed|ERROR'; then
    echo "no result after $((SECONDS - t0))s:"; docker logs $C 2>&1 | grep -E 'ERROR|failed' | tail -3
    docker rm -f $C >/dev/null 2>&1; exit 1
  fi
  sleep 3
done
echo "done after $((SECONDS - t0))s"
docker rm -f $C >/dev/null

$PY - <<'PY'
import csv, json, os
from datetime import datetime

rows = [json.loads(line) for line in open("data/output.jsonl")]
scored = [r for r in rows if str(r.get("invalid")).lower() != "true"]
flagged = [r for r in scored if r.get("predicted_label") == "anomaly"]
print(f"{len(rows)} windows: {len(flagged)} anomaly, {len(scored) - len(flagged)} normal, "
      f"{len(rows) - len(scored)} invalid (not scored)")
print("highest scores:")
for r in sorted(scored, key=lambda r: -r["anomaly_score"])[:5]:
    sensors = {k[len("sensor_score_"):]: v for k, v in r.items() if k.startswith("sensor_score_") and v is not None}
    top = f"  most from {max(sensors, key=sensors.get)}" if sensors else ""
    print(f"  {r['start_timestamp']} to {r['finish_timestamp']}  {r['anomaly_score']:.3f}  {r['predicted_label']}{top}")

if os.path.exists("data/reference.csv"):
    ref = {round(float(r["finish_timestamp"])): r for r in csv.DictReader(open("data/reference.csv"))}
    same = diff = matched = 0
    for r in rows:
        p = ref.get(round(datetime.fromisoformat(r["finish_timestamp"]).timestamp()))
        if not p:
            continue
        matched += 1
        same += r["predicted_label"] == p["predicted_label"]
        if r.get("anomaly_score") is not None and p["anomaly_score"]:
            diff = max(diff, abs(r["anomaly_score"] - float(p["anomaly_score"])))
    print(f"vs data/reference.csv ({len(ref)} windows): {matched} matched, labels the same on {same}, "
          f"largest score difference {diff:.1e}")
PY
