# Manual Generation Agent (MGA) on the edge

Writes a step-by-step manual from a procedure video, on your own GPU. Each step comes back with
its instruction text and a time range in the video. The image is built from the platform's
canonical `mga` blueprint with `max_new_tokens` 16384 and `min_temporal_similarity_threshold` 0.0,
and is served over HTTP.

> **Status (current builds):** runs on a Jetson Thor once its memory is free (see below). On a DGX
> Spark, images built today fail at start-up, at any `gpu_memory_utilization` from 0.6 to 0.75
> (see [Measured](#measured)): a known platform issue being fixed. An image built on 2026-12-01,
> with an earlier platform release, runs on the same Spark, so the device itself is fine.

**GPU only.** MGA runs Newton-Fusion 1.0 and Whisper, which are in the CUDA flavors only. There is
no CPU image, so no MacBook or Raspberry Pi.

| device | build flavor | image size |
|---|---|---|
| DGX Spark | `gpu` (`wolfi-cuda`), `install.sh … spark` | 39.5 GB |
| Jetson AGX Thor | `gpu` (`wolfi-cuda`), the same image, `install.sh … thor` | 39.5 GB |

`install.sh` sets the right Docker GPU flags for each device ([Flavors](../README.md#flavors)).

## Before you start

- Follow [Setup](../README.md#setup): `.env.prod` holds `ATAI_API_KEY` and
  `ATAI_API_ENDPOINT=https://platform.u1.archetypeai.app/api`.
- The device needs ~80 GB free while it loads the image (the archive plus the image).
- Run one of these 37 GB models at a time per device (Fusion model, TVA or MGA).
- **Free the device's memory before you start the model.** The model's engine reserves 90% of the
  device's memory when it loads (about 119 GB on a Jetson Thor or DGX Spark) and refuses to start
  if that much isn't free: stop other GPU workloads (other models, other demos), then flush the
  page cache with `sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'` and check `free -g`. If
  it isn't free, the container log says `the KV budget could not be resolved: gpu memory
  utilization 0.9 … lower the utilization or free the device`.

## 1. Build

On your laptop, in the repo folder:

```sh
bash examples/omega-encoder-agent/build.sh --env prod --source-key mga --key mga-http \
  --transport http --set max_new_tokens=16384 --set min_temporal_similarity_threshold=0.0 gpu
```

This registers an edge copy of `mga` in your "Edge Package - Manual Generation" project, with those
values, then builds one GPU image (`gpu`) that runs on a DGX Spark and a Jetson Thor. The build takes
~25 min.

**The prompt** is a blueprint value too. The image uses the platform's default prompt unless you
add `--set prompt="…"` to the build command. A request can also send its own prompt (see
[Sending your own requests](#sending-your-own-requests)).

The package ids go in `packages.prod.mga-http.env`, and each image's private key in
`delivery-prod-mga-http-<flavor>/`. Back the keys up: nothing else opens the images
([Keys](../README.md#keys)).

## 2. Prepare the data

`run.sh` reads the procedure video from `data/clip.mp4`, and (optionally) the platform's manual
for the same video from `data/reference.json` to compare against. These steps use the narrated
tire-change video from the public
[manual-generation-agent-example](https://github.com/archetypeai/manual-generation-agent-example):

```sh
git clone https://github.com/archetypeai/manual-generation-agent-example ../manual-generation-agent-example
E=../manual-generation-agent-example
mkdir -p data-mga
cp $E/data/clips/tire_i2JWkDyg26A.mp4 data-mga/clip.mp4
cp $E/reference/mga-output-tire_i2JWkDyg26A-serving.json data-mga/reference.json
```

To write a manual of your own procedure, put your video in `clip.mp4`. `reference.json` is
optional.

## 3. Install on the device

One command on the laptop gets the image onto the device with its key, the data, the clients and
the scripts, and loads it into Docker:

```sh
bash examples/omega-encoder-agent/install.sh --env prod --key mga-http --data data-mga \
  thor user@my-thor --device-download --background            # a Spark: see the status note
```

- **`--device-download`**: the device downloads the image itself. The laptop passes it only
  short-lived download links (never the API key), with a fresh one until the download is done.
  Nothing is stored on the laptop, but it must stay online.
- **Without it**, the laptop downloads the image (~40 GB free needed) and copies it to the device.
  That is as fast as the laptop's link to the device.
- **`--background`** runs it detached. Follow it with `tail -f` on the newest
  `logs-install/install-*.log`. It needs SSH key login to the device.
- A dropped connection resumes. Running the same command again continues where it stopped.
- The device checks the image's sha256 before loading it.
- Add `--port-base N` only if ports 9091-9093 are already in use on the device.

## 4. Run

On the device:

```sh
cd ~/edge-mga-http-<you>          # <you>: your laptop login, or install.sh --as NAME
bash examples/mga/run.sh          # the video by path, then inline
bash examples/mga/run.sh path     # one of them
```

`run.sh` starts the agent in a container named `edge-<you>-mga`, waits until it is ready, and asks
for a manual of the video twice:

| test | what it sends |
|---|---|
| `path` | `clip.mp4` by path: `data/` is mounted at `/media` and allowed |
| `inline` | the same video, inline (base64) |

It prints the steps, compares the step count with the platform's manual (from `reference.json`),
and saves the answers to `manual-path.json` and `manual-inline.json`.

The model stays loaded afterwards. A rerun reuses it, even one that is still loading.
`RESTART=1` starts it again.

**Loading takes a while.** The first load of a new image is slow (see [Measured](#measured)).
`run.sh` waits up to an hour (`WAIT_READY`, in seconds). If it gives up, the container keeps
loading: leave it, and rerun `run.sh` later.

**The first request is slow too**, while the GPU code compiles. Send one warm-up request before you
rely on the agent.

**Using less memory (`UTIL`).** `UTIL=0.7 bash examples/mga/run.sh` starts the container with
`gpu_memory_utilization` 0.7 instead of the image's value (it adds `values:` to `mga.yaml`). It
needs an image whose blueprint exposes that value; today's production images don't yet. On a
Jetson Thor, 0.75 and 0.7 write the same manual in the same time (see [Measured](#measured)). The
value applies when the container starts, so add `RESTART=1` on a rerun.

**Stopping it.** Wait until the model is ready, then stop it with `docker rm -f edge-<you>-mga`.
Never remove a container while it is still loading the model.

**DGX Spark memory.** The Spark's GPU shares memory with the CPU, and the model cannot use memory
held by the page cache. If memory is short, flush the cache before loading:

```sh
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
```

## Sending your own requests

The agent answers one request (a video plus optional text) per `POST` on port 9093. Ask on
`/records`: it returns each step's text. `/v0.5/query` returns each step only as
`[timestamp_start, timestamp_end, frame_start, frame_end]` and drops the text. `run.sh` turns
`/records` on in the container's `config.yaml`:

```yaml
connectors:
  sink:
    protocols: [atai-direct-query, atai-records]
  source:
    protocols: [atai-direct-query, atai-records]
    allowed_media_roots: [/media]
    max_request_body_bytes: 67108864
```

Use the client, on the device:

```sh
.venv/bin/python clients/video_query.py --video /media/clip.mp4
.venv/bin/python clients/video_query.py --video data/clip.mp4 --inline --out manual.json
.venv/bin/python clients/video_query.py --video /media/clip.mp4 --prompt "…"   # another prompt for this request
```

- **The prompt.** With no query text, the agent uses the prompt built into the image. `--prompt`
  sends another one with the request.
- **Media.** The device has no data service, so the video cannot be a platform file id. Send it by
  a path under `allowed_media_roots`, inline as base64 (raise `max_request_body_bytes` above its
  2 MiB default), or as a URL the device can open.

See [Settings](../README.md#settings) for the container's `config.yaml`.

## Measured

`run.sh` on the tire-change video in `data-mga`, on a Jetson Thor whose memory was freed first.
Production builds, December 2026: an image built as `wolfi-cuda110` (2026-12-09) and today's single
GPU image, `wolfi-cuda` (2026-12-10).

| Jetson Thor | `wolfi-cuda110` | `wolfi-cuda` |
|---|---|---|
| load, from start to ready | 389 s | 390 s |
| manual, video by path (first request) | 65.8 s, 10 steps | 65.8 s, 10 steps |
| manual, video inline (7.57 MB) | 18.0 s, the same 10 | 18.0 s, the same 10 |

- Both images write the same manual, word for word, by path and inline: from "Stop the car safely
  on a firm level surface and set up a warning triangle and hazard lights." to "Lower the car
  completely, remove the jack, and store the tools and flat tire properly."
- The platform's manual for this video has 21 steps: the device's merges several of them into one.
- **A lower `gpu_memory_utilization`.** A newer build that exposes the value (2026-12-10, built at
  0.75), started at 0.75 and at 0.7 with `UTIL`, on the same Thor:

  | Jetson Thor | 0.75 | 0.7 |
  |---|---|---|
  | load, from start to ready | 390 s | 390 s |
  | manual, video by path (first request) | 65.7 s, 10 steps | 66.0 s, 10 steps |
  | manual, video inline (7.57 MB) | 18.0 s, the same 10 | 18.0 s, the same 10 |
  | requests served at once | 128 | 128 |

  Both write the same manual as the production images, word for word.
- **DGX Spark:** images built today don't start at any value (2026-12-10, on a Spark whose memory
  was freed first, a build that exposes the value, started with `UTIL`). TVA was tested at every value fails the same way.

  | `gpu_memory_utilization` | result |
  |---|---|
  | 0.75, 0.7, 0.69 | `engine startup capture failed: … past the … reserved for them` |
  | 0.68, 0.67 | `the memory profile is inconsistent` (other programs on the device moved memory) |
  | 0.66 | not enough memory for one full-length request |
  | 0.65, 0.6 | `… leave no KV pool`: below the floor |

  MGA at 0.75 fails with the same capture error. A TVA image built on 2026-12-01 loads on the same
  Spark and passes. The Fusion model, on its own, runs on a Spark at 0.75.

When you are done, see [Clean up](../README.md#clean-up). For other problems, see
[Troubleshooting](../README.md#troubleshooting).
