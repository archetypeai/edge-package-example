# Label-Free Anomaly Discovery Agent on the edge

The Label-Free Anomaly Discovery Agent (the platform's `od` blueprint) finds what is unusual in a
batch of sensor data, with no labels and no known-good period. It reads a whole CSV file, cuts it
into windows, describes each window with Newton Omega 1.5 embeddings plus statistics per channel,
fits a Local Outlier Factor (LOF) detector on the file's own windows, and gives every window an
`anomaly_score` and a `predicted_label`. Nothing is fitted ahead of time: each file is scored
against itself.

This guide builds it as an edge package and runs it on your own device. It runs in **batch only**:
the edge image reads one file and writes one result per window, the way the platform runs `od`.

The example data is the public
[MetroPT quickstart](https://github.com/archetypeai/label-free-anomaly-discovery-agent-example-metropt-quickstart)
(an air compressor on a metro train), which also has the platform's results to compare against.

**Everything runs on the device.** Your laptop downloads the image and copies it, its key and the
data to the device. After that, nothing leaves the device, and it needs no API key and no
connection to the platform.

## What you need

- This repo, set up as in the README's [Setup](../README.md#setup), with a `.env.prod` file:

  ```sh
  ATAI_API_KEY=<your API key>
  ATAI_API_ENDPOINT=https://platform.u1.archetypeai.app/api
  ```

- A device with Docker: an Apple Silicon MacBook or a Raspberry Pi 5 (`cpu`), or an NVIDIA DGX
  Spark or NVIDIA Jetson AGX Thor (`gpu`, one image; the `cpu` image runs there too). See the
  device table and prerequisites on the
  [Omega Encoder Agent page](omega-encoder-agent.md#what-you-need).

## 1. Build the image

On your laptop, in this repo's folder:

```sh
bash examples/omega-encoder-agent/build.sh --env prod --source-key od --key od-metropt-file \
  --transport file \
  --set timestamp_column=timestamp \
  --set 'data_columns=["TP2","TP3","H1","DV_pressure","Reservoirs","Oil_temperature","Motor_current"]' \
  --set window_size=360 --set step_size=360 --set attribution=true \
  cpu gpu
```

- `--source-key od` copies the platform's canonical `od` blueprint. No fitting first: `od` fits on
  each file when it runs.
- `--transport file` is the only transport that fits `od`. It scores a file only once the file has
  ended, so it has nothing to answer a single window with over HTTP, WebSocket or MQTT.
- The `--set` values are the quickstart's: the timestamp column, the 7 analog channels, one-hour
  windows (360 rows at one row per 10 s) that don't overlap, and `attribution`, which adds a score
  per sensor to each window. Name your own columns for other data; leave `attribution` out for
  scores and labels only.
- The key starts with `od-`, so the edge copy goes into a project called
  "Edge Package - Label-Free Anomaly Discovery", found or created for you.
- Each image builds in about a minute: 0.8 GB for `cpu`, 2.9 GB for `gpu`. Build only the one your
  devices need. The package ids (`pkg_…`) go to `packages.prod.od-metropt-file.env`, the private
  keys to `delivery-prod-od-metropt-file-<flavor>/`. Back them up. See the README's [Keys](../README.md#keys).

## 2. Install it on your device

Put a file from the quickstart and the platform's result for the same file in one folder:

```sh
git clone https://github.com/archetypeai/label-free-anomaly-discovery-agent-example-metropt-quickstart
Q=label-free-anomaly-discovery-agent-example-metropt-quickstart
mkdir -p data-od
cp $Q/data/prepared/metropt_A.csv data-od/input.csv
cp $Q/eval_out/discover/od-metropt_A.csv data-od/reference.csv   # optional: to compare
```

`metropt_A.csv` is about 17 days of data, 144,719 rows: `timestamp` plus the 7 channels. The
reference is optional; without it the run only prints its own results.

Then install, per device:

```sh
K=od-metropt-file
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data data-od mac
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data data-od pi user@my-pi
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data data-od spark user@my-spark
bash examples/omega-encoder-agent/install.sh --env prod --key $K --data data-od thor  user@my-thor
```

A Spark or a Thor gets the `gpu` image. To run the `cpu` image there instead, add `--flavor cpu`
(and `--as <you>-cpu` to keep both).

Each install makes the folder `~/edge-od-metropt-file-<you>` on the device, where `<you>` is your
login name on the laptop. The options (`--port-base`, `--as`, `--device-download`, `--background`)
are on the [Omega Encoder Agent page](omega-encoder-agent.md#3-install-it-on-your-device).

## 3. Run it

On the device, in the install folder:

```sh
cd ~/edge-od-metropt-file-<you>
bash examples/label-free-anomaly-discovery-agent/run.sh
```

The script starts the agent on `data/input.csv`, waits until it has scored the file, removes the
container and prints a summary:

```
reading data/input.csv (144719 rows; up to 1800s)
done after 43s
401 windows: 55 anomaly, 320 normal, 26 invalid (not scored)
highest scores:
  2020-04-12T11:44:50+00:00 to 2020-04-12T12:44:40+00:00  3.875  anomaly  most from H1
  ...
vs data/reference.csv (401 windows): 401 matched, labels the same on 401, largest score difference 6.0e-07
```

**The container doesn't exit by itself.** After it writes the last window, the agent reports
`agent graph completed` in its log and keeps running. `run.sh` waits for that line, then removes
the container. If you run the image yourself, do the same: watch the log (or the output file),
then `docker rm -f` the container.

To score another file, replace `data/input.csv` (and `data/reference.csv`, or delete it) and run
the script again. Every file is fitted and scored on its own.

## Output

`data/output.jsonl`, one record per window:

- `start_timestamp` and `finish_timestamp` of the window.
- `anomaly_score`: the LOF score; higher is less like the rest of the file.
- `predicted_label`: `anomaly` or `normal`.
- `invalid`: the string `"true"` when the window could not be scored (a gap in the data, for
  example), otherwise `"false"`. An invalid window has no score.
- With `attribution`, `sensor_score_<channel>` for each channel: how much that channel made the
  window unusual.

The quickstart's README explains how to read the scores: what LOF flags, choosing a threshold
without labels, and turning windows into episodes a person can review.

## Expected results

On `metropt_A.csv`, built as in step 1: **401 windows, 55 `anomaly`, 320 `normal`, 26 invalid**,
and with the reference, `labels the same on 401` and a largest score difference around `1e-06`
(float rounding). The highest scores fall on April 12 and around April 18, the reported air leak.

The `cpu` and `gpu` images give the same labels; their scores differ by about 1e-07 (float
rounding).

The edge image uses the encoder the platform served when it was built. If the platform later moves
`od` to a newer Omega encoder, a newly built image scores a little differently from a reference
made before the move: compare against a platform run made at the same time.

## Measured

`metropt_A.csv`, 144,719 rows, from `run.sh` start to result; every run matched the platform on
401 of 401 labels, scores to 7e-07:

| | MacBook | Raspberry Pi 5 | DGX Spark | Jetson Thor |
|---|---|---|---|---|
| `cpu` image (`wolfi`, 0.8 GB) | 40–41 s | 189 s | 25 s | 43 s |
| `gpu` image (`wolfi-cuda`, 2.9 GB) | — | — | 25 s (105 s the first time¹) | 27–28 s |

¹ The first GPU run on a device compiles the GPU kernels; `run.sh` keeps them in `~/.cubecl-cache`,
so later runs skip that. Measured 2026-12-23, with other workloads running on the Spark and the
Thor.
