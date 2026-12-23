# Edge package example

Run an Archetype AI agent **on your own device** instead of on the platform. You build the agent
as an **encrypted Docker image** (an *edge package*) on the Archetype AI platform, download it,
and run it with `docker run` on a Mac, a Raspberry Pi 5, an NVIDIA DGX Spark, an NVIDIA Jetson
AGX Thor or an x86-64 Linux machine. Once the image is on the device, the agent, its data and its results stay there: the
device needs no API key and no connection to the platform.

This repo has working examples for six agents:

| agent | what it does | runs on | guide |
|---|---|---|---|
| **Omega Encoder Agent** | Newton Omega 1.5 embeddings for each sensor window and channel | CPU or GPU: Mac, Pi 5, Spark, Thor, x86-64 (CPU) | [docs/omega-encoder-agent.md](docs/omega-encoder-agent.md) |
| **Anomaly Discovery Agent** | an anomaly score and label for each sensor window, from a detector you fit on your data | CPU or GPU: Mac, Pi 5, Spark, Thor, x86-64 (CPU) | [docs/anomaly-discovery-agent.md](docs/anomaly-discovery-agent.md) |
| **Label-Free Anomaly Discovery Agent** | finds the unusual windows in a batch CSV, with no labels and no reference data (batch only) | CPU or GPU: Mac, Pi 5, Spark, Thor | [docs/label-free-anomaly-discovery-agent.md](docs/label-free-anomaly-discovery-agent.md) |
| **Fusion model** | Newton-Fusion 1.0 chat over text, images and video | GPU only: Spark, Thor | [docs/fusion-model.md](docs/fusion-model.md) |
| **Task Verification Agent** | checks a recorded procedure step by step against an SOP | GPU only: Thor (Spark: known issue) | [docs/task-verification-agent.md](docs/task-verification-agent.md) |
| **Manual Generation Agent** | writes a step-by-step manual from a procedure video | GPU only: Thor (Spark: known issue) | [docs/manual-generation-agent.md](docs/manual-generation-agent.md) |

The Omega Encoder Agent and Anomaly Discovery Agent were tested end to end on every device listed,
with results matching the platform's own (the same embeddings to cosine 1.000000, the same anomaly
scores). The Label-Free Anomaly Discovery Agent gave the platform's labels on all 401 windows of a
MetroPT file on every device listed (CPU and GPU images). The three Newton-Fusion agents (Fusion, TVA, MGA) run on a
Jetson Thor once its memory is free. On a DGX Spark the Fusion model runs too; TVA and MGA fail at start-up there, a known platform
issue being fixed. See [Devices tested](#devices-tested).

## How it works

```mermaid
flowchart LR
  s["a blueprint on the platform<br/>(canonical, or your own)"] --> m["edge-ready copy<br/>same graph, edge connectors"]
  m --> b["build on the platform<br/>sealed to your public key"]
  b --> d["download .tar<br/>sha256-checked"] --> v["docker load<br/>check every asset is sealed"]
  v --> r["docker run -e AGENT_ASSET_KEY<br/>on your device"]
```

1. **Pick a blueprint.** A canonical platform blueprint (`omega-embeddings`, `newton-fusion-1-0`,
   `tva`, `mga`) or one you made, such as an anomaly detector fitted on your data.
2. **Register an edge-ready copy.** A platform blueprint leaves its connectors for the platform to
   fill in; the copy names its own instead, so the image can run on its own: `http-minimal` for
   the sensor agents (HTTP, file, WebSocket or MQTT, chosen when the container starts), `http` for
   Fusion, TVA and MGA.
3. **Build** one image per flavor: `cpu`, or `gpu` for every NVIDIA device. The platform encrypts the model files and the blueprint
   to your public key. Your private key never leaves your machine.
4. **Install** the image on the device: download, check its sha256, `docker load`.
5. **Run** it with your private key, and send it data over HTTP, a file, WebSocket or MQTT.

`examples/omega-encoder-agent/build.sh` does steps 2 and 3, and `install.sh` does step 4, for every
agent. Each agent's guide shows step 5.

## Setup

**You need:**

- **An Archetype AI organization with edge package creation enabled.** It is switched on per
  organization; contact Archetype AI support (support@archetypeai.dev) to enable it. Without it,
  the build is refused (see [Troubleshooting](#troubleshooting)).
- **An API key with the developer or admin role.** The scripts put each agent's edge copies and
  packages in a project of yours named "Edge Package - &lt;agent&gt;", created on first use.
- On your laptop: Python 3.10+, Docker, and [`age`](https://age-encryption.org) (`brew install age`).
  On Apple Silicon, put `/opt/homebrew/bin` on your `PATH` so the scripts find `age-keygen`.
- On the device: Docker; for the GPU agents, an NVIDIA driver and the NVIDIA Container Toolkit.
- **Free disk for each image:** about 2 GB for a CPU sensor image (0.8 GB download), about 6 GB
  for a GPU sensor image (2.7 GB), and about 80 GB for a Fusion, TVA or MGA image (39 GB).

```sh
git clone https://github.com/archetypeai/edge-package-example.git
cd edge-package-example
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env.prod     # then set ATAI_API_KEY
```

The scripts take `--env prod` and read `.env.prod` only. Every script prints the endpoint it uses
first. `.env.prod`, your packages and your keys are ignored by git.

## Quick start: the Omega Encoder Agent on a Mac

```sh
# build: register the edge copy and build a CPU image (about 2 minutes)
bash examples/omega-encoder-agent/build.sh --env prod \
  --source-key omega-embeddings --key omega-encoder-agent-http-minimal cpu

# data: one 1,024-row sensor recording, e.g. from the AURSAD quickstart
git clone https://github.com/archetypeai/omega-encoder-example-aursad-quickstart ../omega-encoder-example-aursad-quickstart
mkdir -p data-omega-encoder
cp ../omega-encoder-example-aursad-quickstart/data/roles/library/library_0002.csv data-omega-encoder/input.csv

# install on this Mac, then run it over HTTP
bash examples/omega-encoder-agent/install.sh --env prod \
  --key omega-encoder-agent-http-minimal --data data-omega-encoder/input.csv mac
cd ~/edge-omega-encoder-agent-http-minimal-$(whoami)
bash examples/omega-encoder-agent/http.sh
```

For a Raspberry Pi, DGX Spark or Jetson Thor, give `install.sh` the device type and its SSH
address instead of `mac`, for example `pi user@my-pi`, `spark user@my-spark` or
`thor user@my-thor`. Build the matching flavor first: `cpu` for a Mac or Pi, `gpu` for a Spark or
Thor (one image serves both).

## Build

```sh
bash examples/omega-encoder-agent/build.sh --env prod \
  (--source-key <canonical key> | --source blp_…) --key <name> [--transport http] [--set NAME=VALUE …] \
  cpu|gpu …
```

| option | what it does |
|---|---|
| `--source-key KEY` | copy a canonical platform blueprint: `omega-embeddings`, `newton-fusion-1-0`, `tva`, `mga` |
| `--source blp_…` | or copy a blueprint of yours (for example a fitted anomaly detector) |
| `--key NAME` | the edge copy's name; it also names the package files and key folders |
| `--transport T` | `http-minimal` (default): one image that runs as HTTP, file, WebSocket or MQTT, for the sensor agents. `http`: for Fusion, TVA and MGA |
| `--set NAME=VALUE` | change a blueprint value in the copy; it becomes the image's default (see [Settings](#settings)) |
| `--key-file FILE` | use your own age key file instead of a new key per build (see [Keys](#keys)) |
| `--agent NAME` / `--project prj_…` | which "Edge Package - &lt;agent&gt;" project to use (guessed from `--key`), or a project of your choice |
| `cpu`, `gpu` | the images to build: `cpu` for a Mac or Raspberry Pi, `gpu` for a DGX Spark or Jetson Thor (see [Flavors](#flavors)). `spark` and `thor` still work, as `gpu` |

`build.sh` records what it made in `packages.prod.<key>.env` (the edge copy and each package id)
and keeps each image's private key in `delivery-prod-<key>-<flavor>/asset-key.txt`. Run it again
with another flavor to add an image; flavors already built are skipped.

From another folder or clone, or for a teammate in the same organization, the same `--key` finds
the edge copy already in the project: `build.sh` reuses it when its connectors and values are the
same, and otherwise stops and asks for another `--key`.

| | sensor agents, CPU | sensor agents, GPU | Fusion, TVA, MGA |
|---|---|---|---|
| build time | about 1 minute | 1–3.5 minutes | about 25 minutes |
| image size | 0.8 GB | 2.7 GB | 39.2–39.5 GB |

## Keys

Every image is encrypted to an [age](https://age-encryption.org) key pair:

| half | looks like | where it goes |
|---|---|---|
| **public key** | `age1…` | sent to the platform; the build encrypts the model files and blueprint to it. Safe to share. |
| **private key** | `AGE-SECRET-KEY-1…` | never leaves your side. The container gets it at run time as `AGENT_ASSET_KEY`. |

**Lose the private key and the image can't be opened: there is no recovery.** Back it up (a
password manager or secret store), and never commit it: this repo's `.gitignore` already leaves
out the `delivery*/` folders that hold it.

### A new key for each build (the default)

`build.sh` makes a new key pair for every image and writes it to
`delivery-prod-<key>-<flavor>/asset-key.txt` (mode 600), where `install.sh` picks it up. Nothing
to do but back that file up. The script refuses to overwrite an existing key.

### Your own key pair

To use one key for several images (per site or device group), or to keep the private key in your
own secret store, make the pair yourself with `age-keygen`, from the `age` package:

```sh
brew install age                 # macOS; on Debian / Ubuntu / Raspberry Pi OS: sudo apt install age
age-keygen -o my-edge-key.txt    # prints: Public key: age1…
chmod 600 my-edge-key.txt
```

The file holds both halves:

```
# created: 2026-12-09T13:39:58-08:00
# public key: age1…
AGE-SECRET-KEY-1…
```

Print the public key again at any time with `age-keygen -y my-edge-key.txt`.

Build with it by passing the file to `build.sh`. Only the public half goes to the platform; the
file is copied into the delivery folder as `asset-key.txt`, so `install.sh` works as usual:

```sh
bash examples/omega-encoder-agent/build.sh --env prod \
  --source-key omega-embeddings --key omega-encoder-agent-http-minimal \
  --key-file my-edge-key.txt  cpu
```

Or, with `build_edge_image.py` directly, pass only the public key; it never needs the private one:

```sh
python3 build_edge_image.py --blueprint blp_… --arch arm64 \
  --recipient "$(age-keygen -y my-edge-key.txt)" --out ./delivery-…
```

At run time the container needs the private key line:
`-e AGENT_ASSET_KEY="$(grep AGE-SECRET-KEY my-edge-key.txt)"`.

**What is encrypted:** the model weights, any fitted parts (such as a detector) and the blueprint.
`config.yaml` and the runtime are not. Only the agent runtime can decrypt the image; the `age`
command can't, even with the right key.

## Flavors

An image runs only on the architecture it was built for (`--arch`), with the runtime it was built
with (`--flavor`):

| `--flavor` | runtime | `arm64` | `amd64` |
|---|---|---|---|
| `wolfi` (default) | CPU, Wolfi base | ✅ | ✅ |
| `ubuntu` | CPU, Ubuntu base | ✅ | ✅ |
| `wolfi-cuda` | GPU, every NVIDIA board of the architecture | ✅ DGX Spark (GB10), Jetson Thor | ✅ e.g. H100, L40S, RTX Blackwell |

**One GPU image per architecture.** The runtime compiles its GPU kernels on the device when it
starts, for the GPU it finds, so the same `wolfi-cuda` image runs on a DGX Spark and a Jetson Thor.
The older per-GPU names `wolfi-cuda90`, `wolfi-cuda110` and `wolfi-cuda120` are still accepted by
the platform and build `wolfi-cuda`; packages built with them before December 2026 keep reporting
the old name, and still run on the device they were built for.

`build.sh` builds the two tested `arm64` images by name; for `amd64`, call `build_edge_image.py`
with `--arch` and `--flavor` (see [Keys](#keys) for an example). The image is the same on every
GPU device; only the `docker run` flags differ, and `install.sh` picks them from the device name:

| `build.sh` | `--arch` / `--flavor` | device (`install.sh` name) | `docker run` GPU flags |
|---|---|---|---|
| `cpu` | `arm64` / `wolfi` | Apple Silicon Mac (`mac`), Raspberry Pi 5 (`pi`), any arm64 Linux | none |
| `gpu` | `arm64` / `wolfi-cuda` | NVIDIA DGX Spark (`spark`) | `--gpus all` |
| `gpu` | `arm64` / `wolfi-cuda` | NVIDIA Jetson AGX Thor (`thor`) | `--runtime nvidia -e NVIDIA_VISIBLE_DEVICES=all` (Jetson refuses `--gpus`) |
| — | `amd64` / `wolfi` | x86-64 Linux (CPU) | none |
| — | `amd64` / `wolfi-cuda` | x86-64 Linux with an NVIDIA GPU | `--gpus all` |

The `amd64` images are built with `build_edge_image.py --arch amd64 --flavor …` directly. The
CPU one (`wolfi`) was tested on an x86-64 cloud instance (4 vCPU, Amazon Linux 2023, 2026-12-10),
installed with `install.sh … pi user@host` as a generic CPU device: the Omega Encoder Agent passed
every route and window case, with the same embeddings as the Mac (cosine 1.000000), and the Anomaly
Discovery Agent every route, with the same scores. The `amd64` GPU image (`wolfi-cuda`) has not been
tested yet.

- **A pair the platform doesn't offer** is refused with a 400 when the package is created, before
  any build starts.
- **Fusion, TVA and MGA need `wolfi-cuda`**: Newton-Fusion is only in the CUDA runtimes.
- **GPU flavors need the platform's GPU builder.** If it is not available to you, the build is
  refused with a 501; contact support@archetypeai.dev.
- **A `wolfi-cuda` image runs only on an NVIDIA GPU host**, with `--gpus all` (on a Jetson Thor:
  `--runtime nvidia -e NVIDIA_VISIBLE_DEVICES=all`). The NVIDIA driver library `libcuda.so.1` is
  not in the image: Docker mounts it from the host through the NVIDIA Container Toolkit. There is
  no CPU fallback. Without a GPU the runtime exits at once (`error while loading shared libraries:
  libcuda.so.1`) and the supervisor keeps restarting it, so `docker ps` still says "running".
- **Wolfi** is Chainguard's Linux distribution made for container images: minimal (the image has no
  shell, which is why `build_edge_image.py` reads it with `docker export`), patched quickly, and
  glibc-based. `wolfi-cuda` is the same base with the CUDA libraries added.
- **`ubuntu`** is the same CPU agent on an Ubuntu base, for a device whose glibc the Wolfi build is
  too new for. In Docker an image brings its own glibc, so `wolfi` is the one to use there.
- **`amd64` on an Apple Silicon Mac** runs only under emulation, slowly. Test it on an x86 machine.

## Devices tested

The examples were run end to end on these four devices, and the `amd64` CPU image on an x86-64
cloud instance (see [Flavors](#flavors)). Use them as a reference for what works; other devices
with the same architecture, GPU generation and Docker setup should behave the same.

| | MacBook Pro | Raspberry Pi 5 | NVIDIA DGX Spark | NVIDIA Jetson AGX Thor |
|---|---|---|---|---|
| chip | Apple M5 Pro, 15 cores | BCM2712, 4× Cortex-A76, active cooler | NVIDIA GB10: 20 Arm cores (10 Cortex-X925 + 10 Cortex-A725), Blackwell GPU | NVIDIA Thor: 14 Arm cores, Blackwell GPU (sm_110) |
| memory | 24 GB (Docker Desktop VM: 7.75 GB) | 8 GB | 121 GB unified | 122 GB unified |
| disk | 926 GB | 58 GB | 3.7 TB | 936 GB |
| OS | macOS 26.4 | Raspberry Pi OS Lite 64-bit (Debian 13), kernel 6.18 | Ubuntu 24.04.4 LTS (DGX OS 7.2.3), kernel 6.17 | Ubuntu 24.04.5 LTS, JetPack 7.2 (L4T R39.2.1), kernel 6.8 |
| GPU driver / CUDA | — (no GPU in Docker) | — | 595.71.05 / CUDA 13.2 | 595.78 / CUDA 13.2 |
| Docker | Docker Desktop 4.71.0 (Engine 29.4.1) | 29.8.1 | 29.2.1, default runtime `nvidia` | 29.1.3, default runtime `runc` |
| NVIDIA Container Toolkit | — | — | 1.19.1 | 1.19.1 |
| `build.sh` / `install.sh` name | `cpu` / `mac` | `cpu` / `pi` | `gpu` / `spark` | `gpu` / `thor` |
| image flavor (`--arch arm64`) | `wolfi` (CPU) | `wolfi` (CPU), the same image as the Mac | `wolfi-cuda` | `wolfi-cuda`, the same image as the Spark¹ |
| GPU flags for `docker run` | none | none | `--gpus all` | `--runtime nvidia -e NVIDIA_VISIBLE_DEVICES=all` |
| Python (clients) | 3.14 | 3.13 (`python3-venv` installed) | 3.12 | 3.12 |
| **Omega Encoder Agent** | ✅ every route, every window option | ✅ every route, every window option | ✅ every route, every window option | ✅ every route, every window option |
| **Anomaly Discovery Agent** | ✅ every route | ✅ every route | ✅ every route | ✅ every route |
| **Label-Free Anomaly Discovery Agent** | ✅ MetroPT file, 401 of 401 labels as the platform's | ✅ 401 of 401 | ✅ `gpu` and `cpu` images, 401 of 401 | ✅ `gpu` and `cpu` images, 401 of 401 |
| **Fusion model** | — no CPU image | — no CPU image | ✅ text, image, video (`gpu_memory_utilization` 0.75 at run time, `transcribe_audio=false`) | ✅ text, image, video (`gpu_memory_utilization=0.7`, `transcribe_audio=false`) |
| **Task Verification Agent** | — no CPU image | — no CPU image | ⚠️ current builds don't start (known issue) | ✅ O-ring clip, 3 of 3 verdicts |
| **Manual Generation Agent** | — no CPU image | — no CPU image | ⚠️ current builds don't start (known issue) | ✅ manual of the tire-change video |

¹ The Thor results were first measured with images built as `wolfi-cuda110`, before one `wolfi-cuda`
image served every NVIDIA board. On 2026-12-10 the `wolfi-cuda` images were run again. On the Thor,
the Omega Encoder Agent passed every route and window case, with embeddings identical to the earlier
image's (cosine 1.000000); the Anomaly Discovery Agent gave the same scores on every route; Fusion
answered text, image and video; TVA matched the platform's 3 of 3 verdicts; MGA wrote the same
10-step manual. On the Spark, the Omega Encoder Agent and the Anomaly Discovery Agent passed every
route with the same embeddings and scores. Load times matched the earlier runs, and so did request
times, except Fusion's, which follow the length of each answer.

Fusion, TVA and MGA run on the GPU devices only: Newton-Fusion is compiled into the CUDA runtimes
alone, and its ~37 GB of weights would not fit a Mac's Docker VM or a Pi's 8 GB anyway.

**Known issues with today's Fusion, TVA and MGA images** (being fixed on the platform):

- On a **DGX Spark**, TVA and MGA fail at start-up (`engine startup capture failed: … past the …
  reserved for them`). Their memory share can't be set in today's builds yet. The Fusion model runs
  on a Spark when started with `gpu_memory_utilization` 0.75 ([Fusion guide](docs/fusion-model.md#4-run)).
- On a **Jetson Thor** they run, but the model engine reserves most of the device's memory when it
  loads: stop other GPU workloads and flush the page cache first (see each agent's guide).
- The Fusion model needs `--set gpu_memory_utilization=0.7 --set transcribe_audio=false` at build
  time ([Fusion guide](docs/fusion-model.md#1-build)); a Spark starts the same image with 0.75.

## Install

`install.sh` gets an image onto a device in one command: the download, the sha256 check,
`docker load`, and the clients, scripts and data next to it.

```sh
bash examples/omega-encoder-agent/install.sh --env prod --key <name> --data <file or folder> \
  mac | pi user@my-pi | spark user@my-spark | thor user@my-thor   [options]
```

| option | what it does |
|---|---|
| `--device-download` | the device downloads the image itself. The laptop passes it only short-lived download links, never your API key. Best for the 39 GB images. |
| `--background` | run detached and log to `logs-install/`; for the 39 GB images |
| `--port-base N` | the device's ports: admin N, WebSocket N+1, HTTP N+2 (default 9091) |
| `--as NAME` | your name on a shared device (default: your login), so people don't collide |
| `--flavor cpu` | install the CPU image on a Spark or Thor instead of the GPU one |

By default the laptop downloads the image and copies it over SSH; the device then needs no access
to the platform. Both ways resume: run the same command again after a dropped connection.

On the device, everything is in `~/edge-<key>-<you>`: the image's key, your data, the clients and
the run scripts.

## Run

Every image takes its private key as `AGENT_ASSET_KEY` and serves `/healthz`, `/readyz` and
`/metrics` on port 9091. Without the key the agent doesn't load: `/readyz` answers `503`, and the
log says the blueprint is encrypted but no asset key was supplied. The scripts in each
agent's guide start the container for you; by hand:

```sh
KEY="$(grep AGE-SECRET-KEY ./delivery/asset-key.txt)"
docker run -d --name my-agent -p 9091:9091 -p 9093:9093 \
  -e AGENT_ASSET_KEY="$KEY" agent-delivery:pkg_…
curl -s localhost:9091/readyz
curl -s localhost:9091/metrics | grep agent_state     # 0 idle, 1 loaded, 2 running, 3 stopped
```

A `gpu` image also needs the GPU flags from [Flavors](#flavors), and compiles its GPU kernels
before it is ready (about 5 minutes for a sensor agent on a Jetson Thor). Keep them for the next
container with `--user "$(id -u):$(id -g)" -e HOME=/cache -v ~/.cubecl-cache:/cache` (create the
folder first): later starts take about 20 seconds. The sensor agents' scripts do this for you. The Fusion, TVA and MGA images
take minutes to load, and port 9091 doesn't answer at all until then: give `curl` a timeout
(`--max-time 5`).

| transport | sensor agents (Omega, Anomaly Discovery) | video agents (TVA, MGA) | Fusion | port |
|---|---|---|---|---|
| `http` | one window per `POST /records` (named columns) or `/v0.5/query` | one request (video + text) per `POST /records` | `POST /v1/chat/completions`, `/v1/responses` or `/v0.5/query` | 9093 |
| `file` | reads `/data/input.csv` once, writes `/data/output.jsonl` (the only transport for Label-Free Anomaly Discovery) | — | — | |
| `websocket` | send rows to `ws://host:9092/ws/default`, results come back | — | — | 9092 |
| MQTT | subscribe to a topic of rows, publish a record per window, on your broker | — | — | 1883 |

The sensor agents' `http-minimal` image runs as any of the four, chosen in the `config.yaml` you
mount; the agent guides show each one. The video and chat agents are served over HTTP: the model
loads once and then answers request after request.

## Settings

A blueprint's values (the window, an anomaly detector's `threshold` or `output_embeddings`, a
model's `max_new_tokens`) can be set in up to three places:

| where | how | scope |
|---|---|---|
| **at build time** | `build.sh … --set NAME=VALUE` | the image's default, encrypted with it |
| **per container** | `values: {NAME: VALUE}` in the `config.yaml` mounted at `docker run` | that container; no rebuild |
| **per session** | `POST …/sessions` with `{"values": {…}}` on a running container | that session only, for values the node allows (`GET …/sessions/schema` lists them) |

For example, the Omega Encoder Agent's window (`window_size`, `step_size`) can be changed per
container or per session, so one image serves windows of 256, 512 and 1,024. The Fusion model's
`gpu_memory_utilization` is set per container the same way: 0.7 on a Jetson Thor, 0.75 on a DGX
Spark, from one image.

**A fitted model's settings are fixed at build time.** The Anomaly Discovery Agent's detector keeps
the values it was fitted with: the runtime refuses `window_size`, `step_size`, `threshold` or
`output_embeddings` in a container's `values:` or a session, and the agent doesn't start. Set
`output_embeddings` or `threshold` with `build.sh --set` instead, in a new image; no refit needed.
Another window needs a new fit ([how](docs/anomaly-discovery-agent.md#settings)).

## Clean up

```sh
set -a; . ./.env.prod; set +a
curl -s -X DELETE "${ATAI_API_ENDPOINT%/api}/api/agents/packages/pkg_…" -H "Authorization: Bearer $ATAI_API_KEY"
docker rmi agent-delivery:pkg_…
```

- `DELETE` removes the package and its stored image. Keep the package while you may want the image
  again: `python3 build_edge_image.py --package-id pkg_… --out <its delivery folder>` downloads it
  again, even weeks later.
- The edge copies stay in your "Edge Package - &lt;agent&gt;" projects until you delete them.
- On a Mac, Docker Desktop's disk file does not shrink at once after `docker rmi`;
  **Troubleshoot → Clean / Purge data** gives the space back.

## Troubleshooting

**Edge builds are not enabled for your organization.** `build.sh` registers the edge copy, then
the build itself is refused, and the script exits with status 1:

```
POST /api/agents/packages -> 403: building `edge` packages is not enabled for this organization. A `platform` package, which runs on the platform's own workers, is available to every organization Contact support@archetypeai.dev to unlock it.
  Edge builds are switched on per organization, and yours is not enabled yet: contact Archetype AI support (support@archetypeai.dev) to enable it. Packages already built can still be downloaded with --package-id.
cpu: no package (see above)

not built: cpu
```

Contact support@archetypeai.dev with your organization's name. Once it is enabled, run the same
`build.sh` command again: it reuses the edge copy it already registered.

| you see | why | what to do |
|---|---|---|
| `blueprint validation (agent_runtime check …) failed` | you built a platform blueprint directly | build through `build.sh` (or `make_edge_blueprint.py` first) |
| the runtime keeps restarting, `libcuda.so.1` in its log | a GPU image on a host without the NVIDIA runtime | on a Thor use `--runtime nvidia -e NVIDIA_VISIBLE_DEVICES=all`; elsewhere `--gpus all` |
| the scripts use another endpoint than `.env.prod`'s | your shell profile exports `ATAI_API_KEY` / `ATAI_API_ENDPOINT` | the scripts load `.env.prod` over them; for hand-run Python, `set -a; . ./.env.prod; set +a` |
| `rsync` prints 100% but the file isn't on the device (zsh) | zsh reads `$H:e…` as a variable modifier | write `${H}:path`, not `$H:path` |
| `Permission denied` writing `/data` on Linux | the container's user can't write the mount | add `--user "$(id -u):$(id -g)"` |
| a port is already in use | another agent container uses 9091–9093 | `install.sh --port-base 9491`, or map other host ports |
| `/readyz` answers `503`, the log says no asset key was supplied | the container started without its private key | pass `-e AGENT_ASSET_KEY="$(grep AGE-SECRET-KEY delivery/asset-key.txt)"` |
| `the KV budget could not be resolved` (Fusion, TVA, MGA) | not enough free memory for the model's share | stop other GPU workloads, flush the page cache, check `free -g` (see the agent's guide) |
| Fusion on a DGX Spark logs `max_num_seqs lowered`, serves one request at a time | `gpu_memory_utilization` 0.7 is too tight on a Spark | start it with 0.75 (`UTIL=0.75` with `chat.sh`) |
| a GPU container takes minutes to be ready every time; the log says `Unable to open Turso cache` | compiled GPU kernels aren't kept | mount a cache folder (see [Run](#run)) |
| `curl localhost:9091/readyz` hangs | a Fusion, TVA or MGA container is still loading | add `--max-time 5` and retry |

## Files

| file | what it is |
|---|---|
| `examples/omega-encoder-agent/build.sh` | Register an agent's edge copy and build its images (all agents). |
| `examples/omega-encoder-agent/install.sh` | Download, check and load an image on a device, with its key, data, clients and scripts (all agents). |
| `examples/omega-encoder-agent/{file,http,websocket,mqtt}.sh` | Run a sensor agent over each transport, on the device. |
| `examples/fusion-model/chat.sh`, `examples/tva/run.sh`, `examples/mga/run.sh` | Run the GPU agents on the device. |
| `make_edge_blueprint.py` | Register an edge-ready copy of a blueprint for one transport. |
| `build_edge_image.py` | Build, download, verify and export an edge image, and print its `docker run` command. |
| `edge_project.py` | Find or create an agent's "Edge Package - &lt;agent&gt;" project. |
| `clients/` | Small Python clients: HTTP, WebSocket, chat and video queries, and a sample CSV writer. |
| `docs/` | One guide per agent. |
| `.env.example` | Template for `.env.prod`: `ATAI_API_KEY` and `ATAI_API_ENDPOINT`. |

## License

[Apache License 2.0](LICENSE).
