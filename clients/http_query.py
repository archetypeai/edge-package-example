#!/usr/bin/env python3
"""Send a CSV to an edge image built with `--transport http`, one window per request.

    python3 clients/http_query.py data/input.csv --window 256 --step 256
    python3 clients/http_query.py data/input.csv --window 48 --step 8 --columns xmeas_1 ... xmv_11

Each request carries the latest `--window` samples of every data column, one list per column
(`data.numeric_array`), as the platform's served agents take them. It goes to `/records`, which
answers with named columns, one record per window, like the batch output. Use `--path
/v0.5/query` for the positional answer instead.

A full window of 12 channels x 1,024 samples (a 114 KB body) is accepted.

With `--session ses_…` a request goes to a session opened on the running image with its own
values (e.g. another window_size), by the X-Atai-Session header. A request longer than that
session's window comes back as several records, one per window. See the README's sessions example.
"""

from __future__ import annotations

import argparse
import csv
import json
import time

import requests


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("csv", help="input CSV: a timestamp column, then the data columns")
    parser.add_argument("--url", default="http://localhost:9093", help="the image's serving address")
    parser.add_argument("--path", default="/records", choices=["/records", "/v0.5/query"])
    parser.add_argument("--window", type=int, required=True, help="samples per request (the blueprint's window_size)")
    parser.add_argument("--step", type=int, help="samples between requests (default: --window)")
    parser.add_argument("--timestamp-column", default="timestamp")
    parser.add_argument("--columns", nargs="+", help="data columns, in order (default: every other column)")
    parser.add_argument("--limit", type=int, help="stop after this many requests")
    parser.add_argument("--session", help="send to this session (ses_…), opened with its own values; default: the image's own")
    args = parser.parse_args()

    with open(args.csv, newline="") as handle:
        rows = list(csv.DictReader(handle))
    columns = args.columns or [c for c in rows[0] if c != args.timestamp_column]
    series = [[float(row[c]) for row in rows] for c in columns]

    step = args.step or args.window
    starts = range(0, len(rows) - args.window + 1, step)
    for n, start in enumerate(starts):
        if args.limit is not None and n >= args.limit:
            break
        body = {
            "model": "edge",
            "query": "",
            "events": [
                {
                    "type": "data.numeric_array",
                    "event_data": {"contents": [s[start : start + args.window] for s in series]},
                }
            ],
        }
        began = time.monotonic()
        headers = {"X-Atai-Session": args.session} if args.session else None
        response = requests.post(f"{args.url}{args.path}", json=body, headers=headers, timeout=120)
        elapsed_ms = (time.monotonic() - began) * 1000
        if response.status_code >= 400:
            raise SystemExit(f"window at row {start}: HTTP {response.status_code}: {response.text[:500]}")
        print(f"window at row {start}  {elapsed_ms:.0f} ms  {summarize(response.json())}")


def summarize(answer: dict) -> str:
    """One line per answer: the record count, and each record's fields with vectors shortened."""
    # /records: {"data": [{column: value, …}, …]}
    # /v0.5/query: {"response": {"response": [[value, …], …]}}, one flat list per window
    records = answer.get("data")
    if records is None:
        records = (answer.get("response") or {}).get("response") or []
    if not isinstance(records, list):
        return json.dumps(answer)[:300]
    out = []
    for record in records:
        if isinstance(record, dict):
            out.append(
                {k: (f"[{len(v)} floats]" if isinstance(v, list) else v) for k, v in record.items()}
            )
        else:
            out.append(f"[{len(record)} values]" if isinstance(record, list) else record)
    return f"{len(records)} record(s) {json.dumps(out)[:400]}"


if __name__ == "__main__":
    main()
