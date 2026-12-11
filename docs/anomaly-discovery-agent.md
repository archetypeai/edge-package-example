# Anomaly Discovery Agent on the edge

The Anomaly Discovery Agent scores process data window by window: Omega embeddings plus a
detector fitted on normal operation. Each window gets an `anomaly_score` and a `predicted_label`.
This guide builds it as an edge package and runs it on your own device over file, HTTP, WebSocket
or MQTT.

The example is the public
[TEP quickstart](https://github.com/archetypeai/anomaly-discovery-agent-example-tep-quickstart)
(the Tennessee Eastman Process). You fit the detector there, then build its blueprint for the edge
with the same scripts as the [Omega Encoder Agent](omega-encoder-agent.md).

**Everything runs on the device.** Your laptop downloads the image and copies it, its key and the
data to the device. After that, nothing leaves the device, and it needs no API key and no
connection to the platform.

## What you need

- This repo, set up as in the README's [Setup](../README.md#setup), with a `.env.prod` file:

  ```sh
  ATAI_API_KEY=<your API key>
  ATAI_API_ENDPOINT=https://platform.u1.archetypeai.app/api
  ```

- A device with Docker: an Apple Silicon MacBook or a Raspberry Pi 5 (`cpu`), an NVIDIA DGX Spark
  or an NVIDIA Jetson AGX Thor (both `gpu`, one image), or an x86-64 Linux machine (an `amd64`
  CPU image, see the README's [Flavors](../README.md#flavors)). See the device table and prerequisites on the
  [Omega Encoder Agent page](omega-encoder-agent.md#what-you-need).

## 1. Fit the detector

Fit it with the [TEP quickstart](https://github.com/archetypeai/anomaly-discovery-agent-example-tep-quickstart),
with its `.env` set to your production key. It fits the detector at a window of 48 rows, step 8,
promotes the best fit to a blueprint (`blp_…`), and sets its alarm threshold. About 20 minutes:

```sh
git clone https://github.com/archetypeai/anomaly-discovery-agent-example-tep-quickstart
cd anomaly-discovery-agent-example-tep-quickstart
mv fit/out fit/out.repo; mv eval_out eval_out.repo   # the authors' run: set it aside, or every stage resumes it
python3 prep/preflight_roles.py                       # check the role files in the repo
python3 fit/optimize.py                               # fit and score the settings
python3 fit/calibrate.py                              # promote the best, score normal data
python3 fit/operating_point.py --false-alarms-per-week 1 --windows-in-a-row 3   # set the threshold
python3 fit/test.py                                   # optional: test it once on held-out data
python3 -c "import json; print(json.load(open('fit/out/operating_point_state.json'))['blueprint']['id'])"
```

The last line prints the blueprint id: the `--source` below. For reference, the optimization gives
validation macro-F1 0.85 (`n_neighbors` 5). The quickstart's README explains each stage and the
threshold choice. Its `fit/app_blueprint.py` (embeddings on) isn't needed here: step 2 sets that.

## 2. Build the image

On your laptop, in this repo's folder:

```sh
bash examples/omega-encoder-agent/build.sh --env prod \
  --source blp_… --key ad-tep-http-minimal --set output_embeddings=true  cpu gpu
```

- `--source` is the blueprint from step 1.
- `--set output_embeddings=true` adds the Omega embeddings (66 fields on the TEP data) to each
  window's score and label. Leave it out for scores and labels only.
- `--set threshold=…` changes the alarm threshold without fitting again: the scores stay the same,
  only the labels move.
- These are baked into the image. A fitted detector can't change them at run time (see
  [Settings](#settings)), so build one image per choice, each with its own `--key`.
- The key starts with `ad-`, so the edge copy goes into a project called
  "Edge Package - Anomaly Discovery", found or created for you.
- The built window (48, step 8) is read from the blueprint, so the run scripts use it.
- Each image builds in about a minute: 0.8 GB for `cpu`, 2.7 GB for `gpu`. The package
  ids (`pkg_…`) go to `packages.prod.ad-tep-http-minimal.env`, the private keys to
  `delivery-prod-ad-tep-http-minimal-<flavor>/`. Back them up. See the README's
  [Keys](../README.md#keys).

## Settings

The detector was fitted with its window, threshold and output settings, and the runtime keeps them
together: it refuses any of these in a container's `values:` or a session, even the same value, and
the agent doesn't start (`blueprint resolve error: … the model fitted in detection_head depends on
it`). So:

| setting | change it with | refit? |
|---|---|---|
| `output_embeddings` | `build.sh --set output_embeddings=true` (or `false`), a new image | no |
| `threshold` | `build.sh --set threshold=1.3`, a new image | no |
| `window_size`, `step_size` | fit a new detector ([Use another window](#use-another-window)) | yes |

## 3. Install it on your device

The input is a TEP CSV: `timestamp` (epoch seconds) plus the 33 tags the detector reads,
`xmeas_1`–`xmeas_22` and `xmv_1`–`xmv_11`. To check the image end to end, write a 96-row sample:

```sh
python3 clients/sample_csv.py tep data-ad/input.csv
```

The sample is random values from a fixed seed. It checks decryption, connectors and windows, not
detection quality. For real results, use a CSV from the quickstart's data with the same columns.

Then install, per device:

```sh
K=ad-tep-http-minimal
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data data-ad/input.csv mac
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data data-ad/input.csv pi    user@my-pi
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data data-ad/input.csv spark user@my-spark
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data data-ad/input.csv thor  user@my-thor
```

Each install makes the folder `~/edge-ad-tep-http-minimal-<you>` on the device, where `<you>` is
your login name on the laptop. The options (`--port-base`, `--as`, `--device-download`,
`--background`) are on the [Omega Encoder Agent page](omega-encoder-agent.md#3-install-it-on-your-device).

## 4. Run it

On the device, in the install folder:

```sh
cd ~/edge-ad-tep-http-minimal-<you>
bash examples/omega-encoder-agent/file.sh
bash examples/omega-encoder-agent/http.sh
bash examples/omega-encoder-agent/websocket.sh
bash examples/omega-encoder-agent/mqtt.sh
```

Run them with no arguments. That runs case `a`, the blueprint as built: window 48, step 8.
**Do not use `all` or another window.** The detector was fitted at 48 / 8, and the runtime refuses
any `window_size` or `step_size` in `values:` or a session, even 48 / 8 itself. To use another
window, fit a new detector at it (see [Use another window](#use-another-window)).

| route | what the script does | expected on the 96-row sample |
|---|---|---|
| file | reads `data/input.csv` once, writes one JSON line per window | 7 windows |
| http | sends the 96 rows in one request to `/records` | 7 records |
| websocket | streams the rows at 100 a second, a result per window | 7 results |
| MQTT | publishes the rows to a local broker, a message per window back | 7 messages |

The scripts wait for results up to `WAIT_MAX` (300 s, 900 s on a GPU device), so a slow device only
takes longer. On a GPU device they keep the compiled GPU kernels in `~/.cubecl-cache`, so only the
first container compiles them (about 5 minutes on a Jetson Thor; then about 20 seconds). Embeddings on or off is chosen at build time (step 2), not per run.

To run the agent yourself, without the scripts, see
[Run it by hand](omega-encoder-agent.md#run-it-by-hand). Keep the window at 48 / 8.

## Output

One record per window:

- `start_timestamp` and `finish_timestamp` of the window.
- `anomaly_score`: higher is less like normal operation.
- `predicted_label`: `normal` or `anomaly`, from the fitted threshold.
- `invalid`: the string `"true"` when the window could not be scored, otherwise `"false"`.
- With embeddings on, 66 embedding fields.

With embeddings, a window's result is about 280 KB. That is above MQTT's default 256 KiB packet
limit, so the MQTT sink needs `max_outgoing_packet_size` raised (`mqtt.sh` sets 4 MiB).

## Expected results

On the 96-row sample: **7 windows** at window 48, step 8, each with `anomaly_score`,
`predicted_label` and `invalid`. The sample is random, so every window is `anomaly`. For reference,
one fit gave first scores of 1.2798, 1.3037 and 1.2334, the same on every device. Embeddings on a
GPU match the CPU's to about 0.0001 (float rounding).

On real TEP data, compare against the scores from the quickstart's batch run of the same file.

## Measured

Case `a` on the 96-row sample (7 windows):

| | MacBook (`wolfi`) | Raspberry Pi 5 (`wolfi`) | DGX Spark (`wolfi-cuda`) | Jetson Thor (`wolfi-cuda110`)¹ |
|---|---|---|---|---|
| http, one 96-row request | 7.8–9.2 s | 35.5–37.8 s | 0.39–0.40 s | 0.99 s |
| per window | ~1.1–1.3 s | ~5 s | ~56 ms | ~140 ms |
| file, start to 7 windows | 13 s | 37–40 s | 10 s (mostly GPU warm-up) | 18 s |
| MQTT, start to 7 messages | 7 messages | 35 s | 8 s | 14 s |
| websocket | 7 results | 7 results | 7 results | 7 results |
| image | 0.8 GB | the MacBook's | 2.7 GB | 2.7 GB |

¹ The Thor results were first measured with images built as `wolfi-cuda110`, before one `wolfi-cuda`
image served every NVIDIA board. On 2026-12-10 the `wolfi-cuda` images were run again. On the Thor,
the Omega Encoder Agent passed every route and window case, with embeddings identical to the earlier
image's (cosine 1.000000); the Anomaly Discovery Agent gave the same scores on every route; Fusion
answered text, image and video; TVA matched the platform's 3 of 3 verdicts; MGA wrote the same
10-step manual. On the Spark, the Omega Encoder Agent and the Anomaly Discovery Agent passed every
route with the same embeddings and scores. Load times matched the earlier runs, and so did request
times, except Fusion's, which follow the length of each answer.

An x86-64 cloud instance (4 vCPU) with the `amd64` CPU image gave the same 7 windows and scores on
every route; one 96-row HTTP request took 1.2 s.

## Use another window

The window is part of the fitted model: the detector learned what normal looks like from windows of
48 rows taken every 8, and its scores mean nothing for other windows. So another window means a new
detector and a new image, not a setting. The runtime enforces this: a `window_size` or `step_size`
value on a fitted detector stops the agent at start with
`blueprint resolve error: step_size: the model fitted in detection_head depends on it`.

1. Check the window suits the data, then fit at it, in the TEP quickstart:

   ```sh
   python3 prep/run_preflight.py --window-size 96 --step-size 16
   python3 fit/optimize.py --new --window 96 --step 16
   python3 fit/calibrate.py
   python3 fit/operating_point.py --false-alarms-per-week 1 --windows-in-a-row 3
   python3 fit/test.py               # optional; then read the new id as in step 1
   ```

2. Build it under a new key, so it doesn't replace the 48 / 8 image:

   ```sh
   bash examples/omega-encoder-agent/build.sh --env prod \
     --source blp_… --key ad-tep-w96-s16 --set output_embeddings=true cpu
   ```

3. Install and run it as above, with `--key ad-tep-w96-s16`. The scripts read the built window from
   the blueprint, so case `a` runs at 96 / 16.

## How it differs from the Omega Encoder Agent

| | Omega Encoder Agent | Anomaly Discovery Agent |
|---|---|---|
| input | AURSAD operation: 1,024 rows, 12 channels | TEP CSV: `timestamp` + 33 tags, e.g. 96 rows |
| window | 1,024 / 1,024, or any other | 48 / 8 only (the fit) |
| run scripts | any case, `all` | case `a` only |
| http client by hand | `--window 1024` | `--window 48 --step 8 --columns xmeas_1 … xmv_11` |
| websocket rate | `--rate 100` (the sensor's rate) | the real process has one row per 3 minutes; replay faster, but paced |
| output per window | embeddings | `anomaly_score`, `predicted_label`, `invalid`, plus embeddings |
| check against | the platform's embeddings (cosine 1.000000) | the quickstart's batch scores |

For troubleshooting (Linux `--user` for `/data`, the Thor's `--runtime nvidia`, zsh `${H}:`,
ports), see the [Omega Encoder Agent page](omega-encoder-agent.md#troubleshooting) and the README's
[Troubleshooting](../README.md#troubleshooting).
