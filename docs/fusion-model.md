# Fusion model on the edge

Newton-Fusion 1.0 chat over text, images and video, on your own GPU. The image serves an OpenAI-compatible chat endpoint over HTTP. It is built from the
platform's canonical `newton-fusion-1-0` blueprint.

> **Status (current builds):** runs on a Jetson Thor and a DGX Spark once the device's memory is
> free (see below), from the same image: built with `gpu_memory_utilization` 0.7 for the Thor, and
> started with 0.75 on the Spark (`UTIL=0.75`, see [Run](#4-run)). Text, images and video; audio
> input is not available on the edge yet.

**GPU only.** Newton-Fusion runs in the CUDA flavors only. There is no CPU image, so no MacBook or
Raspberry Pi.

| device | build flavor | image size |
|---|---|---|
| DGX Spark | `gpu` (`wolfi-cuda`), `install.sh … spark` | 39.2 GB |
| Jetson AGX Thor | `gpu` (`wolfi-cuda`), the same image, `install.sh … thor` | 39.2 GB |

`install.sh` sets the right Docker GPU flags for each device ([Flavors](../README.md#flavors)).

## Before you start

- Follow [Setup](../README.md#setup): `.env.prod` holds `ATAI_API_KEY` and
  `ATAI_API_ENDPOINT=https://platform.u1.archetypeai.app/api`.
- The device needs ~80 GB free while it loads the image (the archive plus the image).
- Run one of these 37 GB models at a time per device (Fusion model, TVA or MGA).
- **Free the device's memory before you start the model.** The model's engine reserves the share
  of the device's memory set by `gpu_memory_utilization` when it loads (0.7, about 92 GB, on a
  Jetson Thor; 0.75, about 98 GB, on a DGX Spark) and refuses to start if that much isn't free:
  stop other GPU workloads (other models, other demos), then flush the page cache with `sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'` and check `free -g`. If
  it isn't free, the container log says `the KV budget could not be resolved: gpu memory
  utilization 0.7 … lower the utilization or free the device`.

## 1. Build

On your laptop, in the repo folder:

```sh
bash examples/omega-encoder-agent/build.sh --env prod --source-key newton-fusion-1-0 \
  --key newton-fusion-1-0-http --transport http \
  --set gpu_memory_utilization=0.7 --set transcribe_audio=false  gpu
```

Both settings are needed for an edge image today:

- `gpu_memory_utilization=0.7`: the share of the device's memory the model engine reserves when it
  loads. The blueprint's default (0.92) asks for more than a Spark or Thor ever has free, so an image
  built without it never starts. 0.7 is right for a Jetson Thor. A DGX Spark starts the same image
  with 0.75 ([Run](#4-run)): at 0.7 it serves one request at a time, at 0.75 about a hundred.
  Lower values such as 0.45 leave the engine no room and fail; 0.85 and above fail on a Spark.
- `transcribe_audio=false`: the platform's `newton-fusion-1-0` transcribes audio through a service
  that exists only on the platform, so on a device the agent stops at start with `transcribe_audio
  needs agent_service_url`. With it off, the image answers text, images and video; audio input is not
  available on the edge for now.

This registers an edge copy of `newton-fusion-1-0` in your "Edge Package - Newton Fusion" project,
then builds one GPU image (`gpu`) that runs on a DGX Spark and a Jetson Thor. The build takes ~25 min.

The package ids go in `packages.prod.newton-fusion-1-0-http.env`, and each image's private key in
`delivery-prod-newton-fusion-1-0-http-<flavor>/`. Back the keys up: nothing else opens the images
([Keys](../README.md#keys)).

## 2. Prepare the data

`chat.sh` asks about one video clip (`clip.mp4`) and one frame of it (`frame.jpg`). Any short clip
works. These steps use a clip from the public
[task-verification-agent-example](https://github.com/archetypeai/task-verification-agent-example):

```sh
git clone https://github.com/archetypeai/task-verification-agent-example ../task-verification-agent-example
mkdir -p data-fusion
cp ../task-verification-agent-example/data/clips/1_pass_2_pass_3_fail_A.mp4 data-fusion/clip.mp4
ffmpeg -ss 5 -i data-fusion/clip.mp4 -frames:v 1 data-fusion/frame.jpg
```

## 3. Install on the device

One command on the laptop gets the image onto the device with its key, the data, the clients and
the scripts, and loads it into Docker:

```sh
bash examples/omega-encoder-agent/install.sh --env prod --key newton-fusion-1-0-http --data data-fusion \
  spark user@my-spark --device-download --background          # or: thor user@my-thor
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
cd ~/edge-newton-fusion-1-0-http-<you>          # <you>: your laptop login, or install.sh --as NAME
bash examples/fusion-model/chat.sh               # all four questions (Jetson Thor)
UTIL=0.75 bash examples/fusion-model/chat.sh     # on a DGX Spark
bash examples/fusion-model/chat.sh text video    # some of them
```

`UTIL` sets `gpu_memory_utilization` for this container (`values:` in its `config.yaml`) instead
of the image's 0.7, so one image serves both devices.

`chat.sh` starts the model in a container named `edge-<you>-fusion`, waits until it is ready, and
asks four things:

| test | what it sends |
|---|---|
| `text` | a text-only question |
| `image` | `frame.jpg`, inline (base64) |
| `video` | `clip.mp4` by path: `data/` is mounted at `/media` and allowed |
| `inline` | the same clip, inline (base64) |

The model stays loaded afterwards. A rerun reuses it, even one that is still loading.
`RESTART=1` starts it again.

**Loading takes a while.** The first load of a new image is slow (see [Measured](#measured)).
`chat.sh` waits up to an hour (`WAIT_READY`, in seconds). If it gives up, the container keeps
loading: leave it, and rerun `chat.sh` later.

**Stopping it.** Wait until the model is ready, then stop it with `docker rm -f edge-<you>-fusion`.
Never remove a container while it is still loading the model.

**DGX Spark memory.** The Spark's GPU shares memory with the CPU, and the model cannot use memory
held by the page cache. Start it with `UTIL=0.75` (see above). If memory is short, flush the cache
before loading:

```sh
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
```

`nvidia-smi` reports no memory figure on the Spark (unified memory).

## Sending your own requests

The image answers `POST /v1/chat/completions`, `/v1/responses` and `/v0.5/query` on port 9093, and
reports readiness on port 9091:

```sh
curl -s localhost:9091/readyz; echo
curl -s localhost:9093/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model": "edge", "messages": [{"role": "user", "content": "Hello"}]}'
```

Or use the client, on the device:

```sh
.venv/bin/python clients/chat.py "Hello"
.venv/bin/python clients/chat.py --image data/frame.jpg --inline "What is on the bench?"
.venv/bin/python clients/chat.py --video /media/clip.mp4 "Describe each step."
```

**Media.** The device has no data service, so media cannot be a platform file id. Send it as:

- **a file path** (best on the edge): mount the folder and allow it in the container's
  `config.yaml` with `connectors: {source: {allowed_media_roots: [/media]}}`.
- **base64, inline**: raise `max_request_body_bytes` above its 2 MiB default (`chat.sh` sets
  64 MiB). Once warm, it is as fast as a path.
- **a URL** the device can open.

See [Settings](../README.md#settings) for the container's `config.yaml`.

### Reasoning

The model reasons before it answers (a `<think>` block). That is slow and counts against
`max_tokens`. `clients/chat.py` turns it off by default and `--think` turns it on (4096 tokens,
shown in the reply). Decoding is greedy, but answers still vary between runs (see [Measured](#measured)).

| how | text | image | video |
|---|---|---|---|
| nothing | no reasoning | reasons, cut off | no reasoning |
| `/no_think` at the end of the prompt | reasons anyway | off | loops until cut off |
| `/no_think` as a system message | reasons anyway | off | off |
| both (the `chat.py` default) | reasons anyway, finishes | off | off |
| `chat_template_kwargs: {enable_thinking: false}`, `think: false` | ignored | | |
| `reasoning_effort`, `frequency_penalty` | HTTP 400, not supported | | |

With reasoning on, one image description took 62 s and was cut off at 1024 tokens. With it off,
it took 7 s and 260 tokens. `temperature: 0.7` also ends the video loop, but the answer then
changes from run to run.

## Measured

`chat.sh` on the clip above (21.6 s, 640x480, 5.4 MB) and one frame of it, with
`transcribe_audio=false`, on devices whose memory was freed first. Production builds, December
2026: on the Thor an image built as `wolfi-cuda110` (2026-12-09) and today's single GPU image,
`wolfi-cuda` (2026-12-10); on the Spark a `wolfi-cuda` image (2026-12-10).

| | Thor, 0.7, `wolfi-cuda110` | Thor, 0.7, `wolfi-cuda` | Spark, 0.75, `wolfi-cuda` |
|---|---|---|---|
| load, from start to ready | 460 s | 458 s | 411 s |
| requests served at once (of 128) | | 128 | 104 |
| text | 1.8 s, 50 tokens | 17.0 s, 530 tokens | 17.8 s, 770 tokens |
| image, inline (0.02 MB) | 11.3 s, 333 tokens | 23.8 s, 725 tokens | 1.6 s, 56 tokens |
| video, by path | 5.1 s, 49 tokens | 6.7 s, 99 tokens | 2.5 s, 56 tokens |
| video, inline (7.25 MB) | 4.6 s, 97 tokens | 3.5 s, 64 tokens | 2.1 s, 54 tokens |

- **The setting per device.** At 0.7 the Spark loads (297 s) but serves one request at a time:
  the engine lowers `max_num_seqs` from 128 to 1 and logs why. At 0.75 it serves 104. The Thor
  serves all 128 at 0.7 and at 0.75 alike, so 0.7 leaves it more memory for everything else.

- Time per request follows the answer's length: the same question got a 2-sentence answer one day
  and a longer one the next. Decoding is not fully deterministic, so wording varies between
  requests.
- Each new container compiles its GPU kernels while it loads, which is most of the load time. While
  it loads, port 9091 doesn't answer at all; give `curl` a timeout (`--max-time 5`).
- Now and then an answer about the video repeats itself (the same step listed over and over)
  until `max_tokens`; asking again usually gives a clean answer. See [Reasoning](#reasoning).

When you are done, see [Clean up](../README.md#clean-up). For other problems, see
[Troubleshooting](../README.md#troubleshooting).
