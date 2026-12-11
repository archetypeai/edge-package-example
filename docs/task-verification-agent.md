# Task Verification Agent (TVA) on the edge

Checks a recorded procedure step by step against an SOP, on your own GPU. Each step comes back
PASSED, FAILED or MISSING, with a reason and a time range. The image is built from the platform's
canonical `tva` blueprint with `max_new_tokens` 5760, and is served over HTTP.

> **Status (current builds):** runs on a Jetson Thor once its memory is free (see below). On a DGX
> Spark, images built today fail at start-up, at any `gpu_memory_utilization` from 0.6 to 0.75
> (see [Measured](#measured)): a known platform issue being fixed. An image built on 2026-12-01,
> with an earlier platform release, runs on the same Spark, so the device itself is fine.

**GPU only.** TVA runs Newton-Fusion 1.0 and Whisper, which are in the CUDA flavors only. There is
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
bash examples/omega-encoder-agent/build.sh --env prod --source-key tva --key tva-http \
  --transport http --set max_new_tokens=5760 gpu
```

This registers an edge copy of `tva` in your "Edge Package - Task Verification" project, with
`max_new_tokens` set to 5760, then builds one GPU image (`gpu`) that runs on a DGX Spark and a Jetson
Thor. The build takes ~25 min.

The package ids go in `packages.prod.tva-http.env`, and each image's private key in
`delivery-prod-tva-http-<flavor>/`. Back the keys up: nothing else opens the images
([Keys](../README.md#keys)).

## 2. Prepare the data

`run.sh` reads three files from `data/`: the clip, its SOP, and (optionally) the platform's
verdict for the same clip to compare against. These steps use the O-ring clip and its 3-step SOP
from the public
[task-verification-agent-example](https://github.com/archetypeai/task-verification-agent-example):

```sh
git clone https://github.com/archetypeai/task-verification-agent-example ../task-verification-agent-example
E=../task-verification-agent-example
mkdir -p data-tva
cp $E/data/clips/1_pass_2_pass_3_fail_A.mp4 data-tva/clip.mp4
cp $E/sop/oring-numbered.txt data-tva/sop.txt
cp $E/reference/serving/tva-output-1_pass_2_pass_3_fail_A.json data-tva/reference.json
```

To check your own procedure, put your video in `clip.mp4` and your SOP in `sop.txt`, one step per
line. `reference.json` is optional.

## 3. Install on the device

One command on the laptop gets the image onto the device with its key, the data, the clients and
the scripts, and loads it into Docker:

```sh
bash examples/omega-encoder-agent/install.sh --env prod --key tva-http --data data-tva \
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
cd ~/edge-tva-http-<you>          # <you>: your laptop login, or install.sh --as NAME
bash examples/tva/run.sh          # the clip by path, then inline
bash examples/tva/run.sh path     # one of them
```

`run.sh` starts the agent in a container named `edge-<you>-tva`, waits until it is ready, and
sends the clip with the SOP as the query, twice:

| test | what it sends |
|---|---|
| `path` | `clip.mp4` by path: `data/` is mounted at `/media` and allowed |
| `inline` | the same clip, inline (base64) |

It prints each step's verdict and reason next to the platform's (from `reference.json`), and saves
the answers to `verdict-path.json` and `verdict-inline.json`.

The model stays loaded afterwards. A rerun reuses it, even one that is still loading.
`RESTART=1` starts it again.

**Loading takes a while.** The first load of a new image is slow (see [Measured](#measured)).
`run.sh` waits up to an hour (`WAIT_READY`, in seconds). If it gives up, the container keeps
loading: leave it, and rerun `run.sh` later.

**The first request is slow too**, while the GPU code compiles: up to ~16 min on a Jetson Thor.
Send one warm-up request before you rely on the agent.

**Using less memory (`UTIL`).** `UTIL=0.7 bash examples/tva/run.sh` starts the container with
`gpu_memory_utilization` 0.7 instead of the image's value (it adds `values:` to `tva.yaml`). It
needs an image whose blueprint exposes that value; today's production images don't yet. On a
Jetson Thor, 0.75 and 0.7 give the same verdicts and timings (see [Measured](#measured)). The
value applies when the container starts, so add `RESTART=1` on a rerun.

**Stopping it.** Wait until the model is ready, then stop it with `docker rm -f edge-<you>-tva`.
Never remove a container while it is still loading the model.

**DGX Spark memory.** The Spark's GPU shares memory with the CPU, and the model cannot use memory
held by the page cache. If memory is short, flush the cache before loading:

```sh
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
```

## Sending your own requests

The agent answers one request (a video plus the SOP) per `POST` on port 9093. Ask on `/records`:
it returns each step's verdict and reason. `/v0.5/query` returns only the numeric columns (times
and frames) and drops the text. `run.sh` turns `/records` on in the container's `config.yaml`:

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
.venv/bin/python clients/video_query.py --video /media/clip.mp4 --sop data/sop.txt
.venv/bin/python clients/video_query.py --video data/clip.mp4 --inline --sop data/sop.txt --out verdict.json
```

- **The SOP travels with each request**, as on the platform, so one image serves every SOP.
- **Media.** The device has no data service, so the video cannot be a platform file id. Send it by
  a path under `allowed_media_roots`, inline as base64 (raise `max_request_body_bytes` above its
  2 MiB default), or as a URL the device can open.

See [Settings](../README.md#settings) for the container's `config.yaml`.

## Measured

`run.sh` on the O-ring clip (21.6 s, 5.4 MB) against its 3-step SOP, on a Jetson Thor whose memory
was freed first. Production builds, December 2026: an image built as `wolfi-cuda110` (2026-12-09)
and today's single GPU image, `wolfi-cuda` (2026-12-10).

| SOP step | Jetson Thor (both images) | platform |
|---|---|---|
| 1. install the O-ring into the blue cap | PASSED (0-10 s) | PASSED |
| 2. thread the cap onto the manifold by hand | PASSED (10-19 s) | PASSED |
| 3. tighten with a wrench to torque | MISSING | MISSING |

| Jetson Thor | `wolfi-cuda110` | `wolfi-cuda` |
|---|---|---|
| load, from start to ready | 388 s | 391 s |
| video by path | 7.6 s | 7.6 s |
| video inline (7.25 MB) | 5.5 s | 5.5 s |

- The same verdicts and reasons, by path and inline, matching the platform's.
- **A lower `gpu_memory_utilization`.** A newer build that exposes the value (2026-12-10, built at
  0.75), started at 0.75 and at 0.7 with `UTIL`, on the same Thor:

  | Jetson Thor | 0.75 | 0.7 |
  |---|---|---|
  | load, from start to ready | 390 s | 390 s |
  | video by path | 7.6 s | 7.6 s |
  | video inline (7.25 MB) | 5.5 s | 5.5 s |
  | verdicts | the same 3 | the same 3 |
  | requests served at once | 128 | 128 |
- The image carries its own speech-to-text model (`whisper-base`) and runs it on the GPU, so the
  agent needs nothing from the platform.
- **DGX Spark:** images built today don't start at any value (2026-12-10, on a Spark whose memory
  was freed first, a build that exposes the value, started with `UTIL`). MGA (tested at 0.75) fails the same way.

  | `gpu_memory_utilization` | result |
  |---|---|
  | 0.75, 0.7, 0.69 | `engine startup capture failed: … past the … reserved for them` |
  | 0.68, 0.67 | `the memory profile is inconsistent` (other programs on the device moved memory) |
  | 0.66 | not enough memory for one full-length request |
  | 0.65, 0.6 | `… leave no KV pool`: below the floor |

  An image built on 2026-12-01 loads on the same Spark in 110 s and gives the same 3 verdicts
  (49.8 s by path on the first request, 5.4 s inline). The Fusion model, on its own, runs on a
  Spark at 0.75.

When you are done, see [Clean up](../README.md#clean-up). For other problems, see
[Troubleshooting](../README.md#troubleshooting).
