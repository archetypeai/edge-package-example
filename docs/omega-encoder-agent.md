# Omega Encoder Agent on the edge

The Omega Encoder Agent turns sensor data into Newton Omega 1.5 embeddings: one 768-number vector
per channel for each window of rows. This guide builds it as an edge package and runs it on your own
device over file, HTTP, WebSocket or MQTT, at any window size from 16 to 1,024 rows.

The agent is the platform's **Omega Embeddings** blueprint (`omega-embeddings`): rows in, a window
of 1,024 rows, the Omega encoder, one record per window out.

**Everything runs on the device.** Your laptop downloads the image from the platform and copies it,
its key and the data to the device. After that, the agent, the data and the client that feeds it
all run on the device. Nothing leaves it, and it needs no API key and no connection to the
platform.

- [What you need](#what-you-need)
- [1. Get the data](#1-get-the-data)
- [2. Build the image](#2-build-the-image)
- [3. Install it on your device](#3-install-it-on-your-device)
- [4. Run it](#4-run-it)
- [Change the window](#change-the-window)
- [Run it by hand](#run-it-by-hand)
- [Output](#output)
- [Expected results](#expected-results)
- [Measured](#measured)
- [Which route, which window](#which-route-which-window)
- [Transport notes](#transport-notes)
- [Troubleshooting](#troubleshooting)

## What you need

- This repo, set up as in the README's [Setup](../README.md#setup), with a `.env.prod` file:

  ```sh
  ATAI_API_KEY=<your API key>
  ATAI_API_ENDPOINT=https://platform.u1.archetypeai.app/api
  ```

- A device with Docker. One image is built per flavor, `cpu` or `gpu`:

  | | MacBook (Apple Silicon) | Raspberry Pi 5 | NVIDIA DGX Spark | NVIDIA Jetson AGX Thor |
  |---|---|---|---|---|
  | build flavor | `cpu` (`wolfi`) | `cpu` (`wolfi`), the MacBook's image | `gpu` (`wolfi-cuda`) | `gpu` (`wolfi-cuda`), the Spark's image |
  | install name | `mac` | `pi` | `spark` | `thor` |
  | GPU flags | none | none | `--gpus all` | `--runtime nvidia -e NVIDIA_VISIBLE_DEVICES=all` |
  | image size | 0.8 GB | 0.8 GB | 2.7 GB | 2.7 GB |

  An x86-64 Linux machine runs an `amd64` CPU image, built with `build_edge_image.py --arch amd64`
  and installed as a `pi` (no GPU flags); see the README's [Flavors](../README.md#flavors).

- On a Linux device (Pi, Spark, Thor): SSH access from your laptop, `docker` installed, your user
  in the `docker` group, and `python3-venv`. On a Pi:
  `curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker $USER`, then log in again.

See the README's [Flavors](../README.md#flavors) for more on each device.

## 1. Get the data

The example input is one screwdriver operation from the public
[AURSAD quickstart](https://github.com/archetypeai/omega-encoder-example-aursad-quickstart):
1,024 rows of 12 sensor channels at 100 Hz (10.24 s), z-scored with the quickstart's library
statistics. That is exactly one window.

Clone the quickstart next to this repo and prepare its data. Then, in this repo's folder:

```sh
mkdir -p data-omega-encoder
cp ../omega-encoder-example-aursad-quickstart/data/roles/library/library_0002.csv data-omega-encoder/input.csv
```

No AURSAD data yet? `install.sh` writes a synthetic CSV of the same shape
(`python3 clients/sample_csv.py omega data-omega-encoder/input.csv`). It checks the plumbing, but
its embeddings cannot be compared to the platform's.

## 2. Build the image

On your laptop, in this repo's folder. One command registers an edge copy of the blueprint and
builds one image per flavor you name:

```sh
bash examples/omega-encoder-agent/build.sh --env prod \
  --source-key omega-embeddings --key omega-encoder-agent-http-minimal  cpu gpu
```

- `--source-key omega-embeddings` copies the platform's blueprint. To build your own copy instead,
  use `--source blp_…`.
- `--key` names the edge copy, its image and its folders. The copy goes into a project called
  "Edge Package - Omega Encoder", found or created for you.
- Name only the flavors you need. A CPU image takes about a minute, a GPU image 1 to 3.5 minutes.
- The script records the blueprint and package ids (`pkg_…`) in
  `packages.prod.omega-encoder-agent-http-minimal.env`. Each image's private key stays in
  `delivery-prod-omega-encoder-agent-http-minimal-<flavor>/asset-key.txt`. Back these folders up:
  nothing else opens the images. See the README's [Keys](../README.md#keys).

The image is built once with plain HTTP connectors. A small `config.yaml` at `docker run` picks the
transport and the window, so one image covers every route. See [How the override
works](#how-the-override-works).

## 3. Install it on your device

On your laptop, in this repo's folder. `install.sh` downloads the image, copies it with its key, the
data, the clients and the run scripts to the device, checks the sha256, loads the image, and sets up
a Python venv for the clients.

```sh
K=omega-encoder-agent-http-minimal
D=data-omega-encoder/input.csv

bash examples/omega-encoder-agent/install.sh --env prod --key $K --data $D mac
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data $D pi    user@my-pi
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data $D spark user@my-spark
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data $D thor  user@my-thor
```

Each install makes one folder on the device, `~/edge-<key>-<you>` (here
`~/edge-omega-encoder-agent-http-minimal-<you>`), where `<you>` is your login name on the laptop.
It holds the image's key in `delivery/`, the data in `data/input.csv`, the clients, the run scripts
and `env.sh` (the package id, GPU flags, blueprint path and ports).

| option | what it does |
|---|---|
| `--port-base N` | use ports N (admin), N+1 (websocket), N+2 (http) on the device instead of 9091–9093 |
| `--as NAME` | your name on a shared device, for the folder and container names (default: your login) |
| `--device-download` | the device downloads the image itself, with a short-lived link, instead of the laptop copying it; faster when the laptop's connection is slow |
| `--background` | run detached and log to `logs-install/`; run the same command again to resume |

## 4. Run it

On the device (`ssh user@my-pi`, or a terminal on the Mac), in the folder `install.sh` made. Each
route has one script:

```sh
cd ~/edge-omega-encoder-agent-http-minimal-<you>
bash examples/omega-encoder-agent/file.sh all
bash examples/omega-encoder-agent/http.sh all
bash examples/omega-encoder-agent/websocket.sh all
bash examples/omega-encoder-agent/mqtt.sh all
```

Each script starts the agent with the right `config.yaml`, sends the data, waits for the results,
prints what it expected and what it got, and removes its containers. With no arguments a script
runs case `a` only. `all` runs every case; you can also name cases, e.g. `http.sh a c`.

| case | file | http | websocket | MQTT | windows out (1,024 rows) |
|---|---|---|---|---|---|
| `a` | built window, 1,024 | built window | built window | built window | 1 |
| `b` | window 256 (`values:`) | window 256 (`values:`) | window 256 (`values:`) | window 256 (`values:`) | 4 |
| `c` | windows 256 and 512, two containers | sessions 512 and 256, one container | two sensors at once, 256 and 512, a session and channel each | 1,024, 256 and 512 from one publish, a session and topic each | 4 and 2 (MQTT: 1, 4 and 2) |
| `d` | | window 256, step 128 (a session): overlapping | | | 7 |

What each route does:

- **file** reads `data/input.csv` once, writes one JSON line per window, then stops. It prints the
  record's fields and whether it ran on GPU or CPU.
- **http** sends the whole CSV in one request to `localhost:9093/records` and gets one record per
  window back. The model stays loaded between requests.
- **websocket** plays the sensor: `clients/ws_stream.py` sends one JSON message per row to
  `ws://localhost:9092/ws/default` at 100 rows a second (`--rate 100`, about 10 s). Each result
  comes back on the same connection as its window fills.
- **MQTT** starts a local Mosquitto broker (`eclipse-mosquitto:2.0.20`) in place of your site's,
  publishes one message per row to `edge/rows`, and counts the messages the agent publishes to
  `edge/results/…`. The agent includes an MQTT client, not a broker.

Settings you can pass to any script:

| variable | default | what it does |
|---|---|---|
| `WINDOWS` | `"256 512"` | the two other windows that cases `b`, `c` and `d` try |
| `WAIT_MAX` | 300 (900 on a GPU device) | seconds to wait for results; raise it on a slow device |
| `KERNEL_CACHE` | 1 | on a GPU device, keep compiled GPU kernels in `~/.cubecl-cache` and reuse them (`0` turns it off) |
| `EXTRA_VALUES` | none | extra blueprint values added to every container's `values:` (not for a fitted detector such as the Anomaly Discovery Agent's, which refuses run-time values) |

## Change the window

Neither way needs a rebuild.

- **`values:`** in the mounted `config.yaml`: the whole container runs at that window. Works on
  every route.

  ```yaml
  values: {window_size: 256, step_size: 256}
  ```

- **Sessions** (`sessions: {enabled: true}` in the config): one running container, one model in
  memory, a window per session. http picks the session per request, websocket per stream (a
  channel), MQTT per subscriber (a topic). Not for file: a file run reads once and stops, and a
  session needs a running agent.

Open a session on the admin port (9091):

```sh
AGENT=$(curl -s localhost:9091/agents/instances | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
S256=$(curl -s -X POST localhost:9091/agents/instances/$AGENT/sessions -H 'Content-Type: application/json' \
  -d '{"values": {"window_size": 256, "step_size": 256}}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
```

- Opening a session loads nothing; it is fast.
- `GET localhost:9091/agents/instances/$AGENT/sessions` lists the sessions,
  `…/sessions/schema` says what a session may set (`window_size`, `step_size`, the columns,
  `max_concurrent_requests`), and `curl -X DELETE …/sessions/$S256` closes one.
- An http request reaches a session by the `X-Atai-Session` header (`clients/http_query.py
  --session $S256`). A request without it goes to the default session, at the built window.

**Two different windows over http.** The client's `--window` is how many CSV rows go into one
request. The session's `window_size` and `step_size` cut each request into output windows:

| command | rows in (one request) | session window / step | windows out |
|---|---|---|---|
| `--window 1024` | 1,024 | 1,024 / 1,024 (default) | 1: rows 0–1023 |
| `--window 1024 --session $S512` | 1,024 | 512 / 512 | 2: rows 0–511, 512–1023 |
| `--window 1024 --session $S256` | 1,024 | 256 / 256 | 4: rows 0–255, …, 768–1023 |

**http or websocket sessions?**

| what is wanted | http + sessions | websocket + sessions |
|---|---|---|
| pick a window per call | yes: one header per request | no: reconnect to another channel per size |
| several live streams, each at its own window | possible, but the client polls | yes: each stream on its own channel |
| one live stream at several windows | send each request twice | possible, but every row goes into two channels |

With MQTT, one topic fans out to every subscriber, so one sensor stream feeds several windows
without being sent twice.

## Run it by hand

The scripts are the quickest check. To run the agent yourself, e.g. as a service that starts with
the device, mount your own `config.yaml` over the image's. In the install folder, `. ./env.sh` sets
`PKG` (the image tag), `GPU` (the flags), `BP` (the blueprint path) and `KEY` (the image's key).

A mounted `config.yaml` must keep its `blueprint:` line. Without it the agent starts, answers
`ready`, and runs nothing.

<details>
<summary><b>http</b>, with sessions</summary>

```sh
cd ~/edge-omega-encoder-agent-http-minimal-<you>
. ./env.sh
cat > my-http.yaml <<EOF
blueprint: $BP
sessions: {enabled: true}
connectors:
  source: {protocols: [atai-direct-query, atai-records]}
  sink: {protocols: [atai-direct-query, atai-records]}
EOF
docker run -d --name omega-http --restart unless-stopped $GPU -p 9091:9091 -p 9093:9093 \
  -v "$PWD/my-http.yaml:/app/config.yaml:ro" -e AGENT_ASSET_KEY="$KEY" agent-delivery:$PKG
curl -s localhost:9091/readyz; echo
.venv/bin/python clients/http_query.py data/input.csv --url http://localhost:9093 --window 1024
```

The first request on a GPU includes warm-up (several seconds); later ones take milliseconds.

**Keep the compiled GPU kernels.** A new GPU container compiles its kernels before it is ready:
about 5 minutes on a Jetson Thor. Mount a cache folder and run as your user, and every later
container reuses them and is ready in about 20 seconds (the scripts do this):

```sh
mkdir -p ~/.cubecl-cache
docker run … $GPU --user "$(id -u):$(id -g)" -e HOME=/cache -v ~/.cubecl-cache:/cache …
```

The cache is per device (about 450 MB), and is filled again after an image update.

</details>

<details>
<summary><b>file</b></summary>

```sh
. ./env.sh
mkdir -p run/data && cp data/input.csv run/data/
cat > run/config.yaml <<EOF
blueprint: $BP
values: {window_size: 1024, step_size: 1024}
connectors:
  source: {format: csv, kind: file, inputs: [/data/input.csv]}
  sink: {format: jsonl, kind: file, path: /data/output.jsonl}
EOF
docker run -d --name omega-file $GPU --user "$(id -u):$(id -g)" -v "$PWD/run/data:/data" \
  -v "$PWD/run/config.yaml:/app/config.yaml:ro" -e AGENT_ASSET_KEY="$KEY" agent-delivery:$PKG
sleep 20; wc -l run/data/output.jsonl                                    # 1
docker rm -f omega-file
```

</details>

<details>
<summary><b>websocket</b></summary>

```sh
. ./env.sh
cat > my-ws.yaml <<EOF
blueprint: $BP
connectors:
  source: {format: json, kind: websocket, channel: default}
  sink: {format: json, kind: websocket, channel: default}
EOF
docker run -d --name omega-ws $GPU -p 9091:9091 -p 9092:9092 \
  -v "$PWD/my-ws.yaml:/app/config.yaml:ro" -e AGENT_ASSET_KEY="$KEY" agent-delivery:$PKG
.venv/bin/python clients/ws_stream.py data/input.csv --url ws://localhost:9092 --rate 100 --linger 20
docker rm -f omega-ws
```

For a stream per session, give each session its own channel with a connector variant, and open
sessions with `"variant": "own-channel"`. Quote the heredoc (`<<'EOF'`) so `${session.id}` stays
literal: the runtime fills it in per session. `connector_variants` belong to an agent, hence the
`agents:` list form:

```yaml
agents:
  - blueprint: agents/omega-encoder-agent-http-minimal/blueprint.yaml
    sessions: {enabled: true}
    connectors:
      source: {format: json, kind: websocket, channel: default}
      sink: {format: json, kind: websocket, channel: default}
    connector_variants:
      own-channel:
        source: {format: json, kind: websocket, channel: "feed/${session.id}"}
        sink: {format: json, kind: websocket, channel: "feed/${session.id}"}
```

Then stream with `ws_stream.py … --channel feed/<session id>`.

</details>

<details>
<summary><b>MQTT</b>, against your broker</summary>

Save as `my-mqtt.yaml`, with your broker's address and topics:

```yaml
blueprint: agents/omega-encoder-agent-http-minimal/blueprint.yaml
connectors:
  source: {format: mqtt, kind: broker, broker: my-broker, client_id: omega-in, topic: sensors/rows, qos: 1, encoding: json, max_incoming_packet_size: 65536}
  sink: {format: mqtt, kind: broker, broker: my-broker, client_id: omega-out, topic: sensors/embeddings, qos: 1, encoding: json, max_outgoing_packet_size: 4194304}
```

```sh
docker run -d --name omega-mqtt --restart unless-stopped $GPU \
  -v "$PWD/my-mqtt.yaml:/app/config.yaml:ro" -e AGENT_ASSET_KEY="$KEY" agent-delivery:$PKG
docker logs omega-mqtt 2>&1 | grep -oE "MQTT (source|sink) connected"
```

| setting | meaning |
|---|---|
| `broker`, `port` (default 1883) | the broker's address: a host name at a site, or a container name on the same Docker network |
| `topic` | source: where rows arrive; sink: where results go |
| `client_id` | one per connection, unique per device; the broker keeps a session per id (`persistent_session`, on by default, queues rows while the agent restarts) |
| `qos: 1` | at-least-once: the broker holds rows the agent has not taken, so none are dropped, even at full speed |
| `encoding: json` | the source's default is `key_value` |
| `max_incoming_packet_size` | raises the 10 KiB default, for wide rows |
| `max_outgoing_packet_size` (sink) | raises the 256 KiB default; a larger result is a protocol error and the sink reconnects in a loop, publishing nothing |

For a window per subscriber, add `sessions: {enabled: true}` and a connector variant whose
`client_id` and sink `topic` contain `${session.id}`, as in `examples/omega-encoder-agent/mqtt.sh`.
A variant replaces the connectors whole, so spell out every MQTT setting in it.

</details>

### How the override works

The blueprint inside the image is encrypted and fixed. The runtime config next to it is plain text
and yours. At start the runtime loads the blueprint, then applies the mounted config over it:
`connectors:` changes the source and sink, `values:` the window, `sessions:` turns sessions on. The
graph and the model never change.

```mermaid
flowchart LR
  subgraph image["Image (built once, encrypted)"]
    bp["blueprint.yaml<br/>source: HTTP<br/>window → Omega encoder<br/>sink: HTTP"]
    w["model weights<br/>(Newton Omega 1.5)"]
  end
  cfg["config.yaml (yours, mounted)<br/>blueprint: agents/…/blueprint.yaml<br/>connectors: websocket, file or MQTT<br/>values: {window_size: 256, step_size: 256}"]
  cfg -- "docker run -v …:/app/config.yaml" --> rt["agent runtime<br/>blueprint + overrides"]
  bp --> rt
  w --> rt
  rt --> out["rows in → window → embeddings → out"]
```

An override can add or change a connector's fields, but not remove one. The `http-minimal` build
leaves out every field another transport would reject, so the same image can become file,
websocket or MQTT. For http's `/records` endpoint, the config adds `protocols` back, as above.

## Output

One record per window:

- `start_timestamp` and `finish_timestamp` of the window.
- One 768-number embedding per channel, keyed by column name (keys in alphabetical order).

Notes:

- Timestamps come out as dates. AURSAD's clock starts near 0, so 21,200 s reads as
  `1970-01-01T05:53:20`.
- `/records` answers `{"query_id", "status", "data": [{…}]}` with named columns. `/v0.5/query`
  answers positionally: `{"response": {"response": [[9216 numbers]]}}` for 12 × 768.

## Expected results

On the AURSAD operation, every route returns the same embedding, and every window matches the
platform's embedding of it at that window: **cosine 1.000000** on a GPU, 0.999999 on a CPU, largest
difference 0.0015 (float rounding).

A quick check is the first number of the first channel, `torque_current[0]`:

| where | `torque_current[0]` |
|---|---|
| the platform | 0.825043 |
| CPU (MacBook, Pi 5) | 0.82490 |
| GPU (Spark, Thor) | 0.82506 |

## Measured

The `http.sh all` cases on the AURSAD operation (1,024 rows), one warm request each, plus the first
request after start (GPU warm-up) and the image builds:

| | MacBook (`wolfi`) | Raspberry Pi 5 (`wolfi`) | DGX Spark (`wolfi-cuda`) | Jetson Thor (`wolfi-cuda110`)¹ |
|---|---|---|---|---|
| a: built window 1,024 (1 window) | 643 ms | 2,214 ms | 24 ms | 62 ms |
| b: window 256, `values:` (4 windows) | 1,643 ms | 8,136 ms | 84 ms | 212 ms |
| c: sessions 512 / 256 (2 / 4 windows) | 1,074 / 1,857 ms | 4,050 / 8,198 ms | 55 / 156 ms | 115 / 219 ms |
| d: window 256, step 128 (7 windows) | 3,639 ms | 14,347 ms | 275 ms | 368 ms |
| first request after start (warm-up) | not measured | about the same as warm | ~6.4 s | ~13 s |
| image, build time | 0.8 GB, ~1 min | (the MacBook's) | 2.7 GB, ~3 min | 2.7 GB, ~1 min |

¹ The Thor results were first measured with images built as `wolfi-cuda110`, before one `wolfi-cuda`
image served every NVIDIA board. On 2026-12-10 the `wolfi-cuda` images were run again. On the Thor,
the Omega Encoder Agent passed every route and window case, with embeddings identical to the earlier
image's (cosine 1.000000); the Anomaly Discovery Agent gave the same scores on every route; Fusion
answered text, image and video; TVA matched the platform's 3 of 3 verdicts; MGA wrote the same
10-step manual. On the Spark, the Omega Encoder Agent and the Anomaly Discovery Agent passed every
route with the same embeddings and scores. Load times matched the earlier runs, and so did request
times, except Fusion's, which follow the length of each answer.

Every route (file, http, websocket, MQTT) returned the expected windows on all four devices, and
on an x86-64 cloud instance (4 vCPU) with the `amd64` CPU image: case a in 693 ms, d in 1,184 ms,
with the same embeddings as the MacBook (cosine 1.000000).

**On a CPU, a window costs about the same whatever its size.** On the Pi 5 each window takes about
2 s, whether 1,024, 512 or 256 rows. So shorter windows are not cheaper per window; there are only
more of them. At 100 Hz a window of 1,024 is 10.24 s of data (about 5× faster than real time on
the Pi), but a window of 256 is 2.56 s (only about 1.3×). That is fine for one sensor and tight for
more: over websocket on the Pi, two sensors at once (256 and 512) lost no rows but fell about two
windows behind, delivered after the stream ended.

## Which route, which window

On a device in the field, the agent is one container that starts with the device and keeps running
(`docker run --restart unless-stopped …`), with the model loaded once.

| need | route | window |
|---|---|---|
| sensors already publish to a broker (most plants) | **MQTT** | one window (`values:`), or a session per subscriber |
| an application on the device asks for embeddings | **http** | the built one, or a session per window an app needs |
| a dashboard or browser streams live | **websocket** | one window (`values:`), or a session per stream |
| a backlog of recordings | **file** | `values:`, a container per run |

**How they map to the platform:** file is like a batch deployment (files in, results out, done).
http with sessions is like a serving deployment with a session per set of values. WebSocket and
MQTT are edge only.

**One window or several?** The agent only turns windows into embeddings, so it encodes whatever
window a session asks for (16–1,024 rows). Embeddings you compare (e.g. against a k-nearest-neighbour
reference set) must share a window. So a deployment that feeds one fitted model runs at that
model's window. One agent serving several windows is also common: multi-scale features, choosing a
window on live data, several apps with their own windows, or sensors at different sample rates.

## Transport notes

**http body.** A request carries one window per column, in the platform's `/v0.5/query` shape:

```json
{"model": "edge", "query": "",
 "events": [{"type": "data.numeric_array", "event_data": {"contents": [[ch0…], [ch1…], …]}}]}
```

A full 12 × 1,024 window is a 114 KB body, and is accepted.

**websocket messages.** One flat JSON object per row, `{"timestamp": 1700000000000, "ch_0": 0.12, …}`.
A bare-number timestamp is **epoch milliseconds** (the client converts the CSV's seconds). The
first client on a channel is the producer; later ones only receive.

**MQTT messages.** The same flat JSON per row on the rows topic; one JSON record per window on the
results topic.

**Health.** The image serves `/healthz`, `/readyz` and `/metrics` on 9091. `agent_state` on
`/metrics` is 0 idle, 1 loaded, 2 running, 3 stopped. Log lines start with a long prefix;
`grep -oE "<start of message>[^=]{0,200}"` prints just the message.

## Troubleshooting

| symptom | fix |
|---|---|
| `no .env.prod` | copy `.env.example` to `.env.prod` and fill in your API key and `ATAI_API_ENDPOINT=https://platform.u1.archetypeai.app/api` |
| file run on Linux crashes with `creating sink output` | the image runs as uid 65532: pass `--user "$(id -u):$(id -g)"` so it can write to your `/data` folder (`file.sh` does) |
| Jetson Thor: "use the NVIDIA Container Runtime" | the Thor refuses `--gpus all`: use `--runtime nvidia -e NVIDIA_VISIBLE_DEVICES=all` |
| Jetson Thor: `libcuda.so.1: cannot open shared object file` | add `-e NVIDIA_VISIBLE_DEVICES=all` |
| `ensurepip is not available` (stock JetPack) | `sudo apt install -y python3.12-venv`, then install again |
| the agent answers `ready` but returns nothing | the mounted `config.yaml` lost its `blueprint:` line |
| websocket: a window never fills | keep `--rate`: unpaced, the agent's queue drops rows silently. Drops show as `message_overflow_drops_total{role="source"}` on `:9091/metrics` |
| websocket: results arrive after the last row | a cold GPU waits for warm-up (~13 s on the Thor); raise `--linger` |
| websocket: an extra or short window | leftover rows from an earlier replay start the next window: restart the container between unrelated replays |
| MQTT: no results, the sink keeps reconnecting | a result is larger than `max_outgoing_packet_size`; raise it |
| `gave up after 300s` | a slow device: `WAIT_MAX=600 bash examples/omega-encoder-agent/http.sh` |
| ports 9091–9093 are taken | install with `--port-base 9491` (scripts), or map other host ports (`-p 9491:9091`) and pass `--url` to the clients |
| copying by hand with `rsync` from zsh lands in a local folder | write `${H}:`, not `$H:`: zsh reads `$H:e…` as a modifier, with no error |
| no internet on the device for `eclipse-mosquitto` | `docker save` it on the laptop and copy it over like the agent's image |

To remove the images and folders afterwards, see the README's [Clean up](../README.md#clean-up).
