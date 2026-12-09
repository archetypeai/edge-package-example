#!/usr/bin/env python3
"""Stream a CSV into an edge image built with `--transport websocket`, and print its results.

    python3 clients/ws_stream.py data/input.csv
    python3 clients/ws_stream.py data/input.csv --rate 100     # pace rows at 100 Hz, like a sensor

Pace a replay with --rate: sent unpaced, the image's source queue overflows and drops rows
silently (see message_overflow_drops_total on :9091/metrics), and a window may never fill.

The image runs a WebSocket server on :9092. Its source and sink share one channel
(`ws://host:9092/ws/<channel>`), so one connection both sends rows and receives results. The
first client to connect is the producer; any later one only receives.

Each CSV row is sent as one flat JSON object. The timestamp goes as epoch milliseconds (a bare
number on this connector is read as ms); a CSV timestamp in seconds is converted. A result
arrives each time the agent completes a window.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json

import websockets


async def run(args: argparse.Namespace) -> None:
    with open(args.csv, newline="") as handle:
        rows = list(csv.DictReader(handle))
    columns = [c for c in rows[0] if c != args.timestamp_column]
    received = 0
    done = asyncio.Event()

    async with websockets.connect(f"{args.url}/ws/{args.channel}", max_size=None) as ws:

        async def receive() -> None:
            nonlocal received
            async for message in ws:
                received += 1
                print(f"result {received}: {summarize(json.loads(message))}")
                if args.expect and received >= args.expect:
                    done.set()

        receiver = asyncio.create_task(receive())
        for row in rows:
            ts = float(row[args.timestamp_column])
            frame = {args.timestamp_column: int(ts * 1000) if args.seconds else int(ts)}
            frame.update({c: float(row[c]) for c in columns})
            await ws.send(json.dumps(frame))
            if args.rate:
                await asyncio.sleep(1 / args.rate)
        print(f"sent {len(rows)} rows; waiting up to {args.linger}s for the last results")
        try:
            await asyncio.wait_for(done.wait(), timeout=args.linger)
        except asyncio.TimeoutError:
            pass
        receiver.cancel()
    print(f"{received} result(s)")


def summarize(record: dict) -> str:
    return json.dumps(
        {k: (f"[{len(v)} floats]" if isinstance(v, list) else v) for k, v in record.items()}
    )[:400]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("csv", help="input CSV: a timestamp column, then the data columns")
    parser.add_argument("--url", default="ws://localhost:9092")
    parser.add_argument("--channel", default="default")
    parser.add_argument("--expect", type=int, help="stop as soon as this many results have arrived (else wait out --linger)")
    parser.add_argument("--timestamp-column", default="timestamp")
    parser.add_argument(
        "--seconds",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="the CSV's timestamps are epoch seconds (default); --no-seconds if already ms",
    )
    parser.add_argument("--rate", type=float, help="rows per second (default: as fast as possible)")
    parser.add_argument("--linger", type=float, default=5.0, help="seconds to wait for results at the end")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
