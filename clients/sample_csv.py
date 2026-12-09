#!/usr/bin/env python3
"""Write a synthetic input CSV, to check an edge image end to end before you have real data.

    python3 clients/sample_csv.py omega data/input.csv     # 12 channels x 1,024 rows at 100 Hz
    python3 clients/sample_csv.py tep   data-ad/input.csv  # the 33 TEP tags x 96 rows, every 3 min

The values are Gaussian noise from a fixed seed, so the same command always writes the same file and
an image's output can be compared run to run: for `omega`, an Omega w256 image's first window starts
`ch_0 = -0.35176784`. This checks plumbing (decryption, connectors, windows), not detection quality.

  omega  `timestamp` (epoch s) + `ch_0`…`ch_11`: AURSAD's 12 signals at 100 Hz. At window 256 it
         makes 4 windows.
  tep    `timestamp` (epoch s) + `xmeas_1`…`xmeas_22`, `xmv_1`…`xmv_11`: the columns the AD TEP
         blueprint reads. At window 48, step 8 it makes 7 windows.
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

START = 1_700_000_000
SHAPES = {
    # rows, seconds between rows, columns
    "omega": (1024, 0.01, [f"ch_{i}" for i in range(12)]),
    "tep": (96, 180, [f"xmeas_{i}" for i in range(1, 23)] + [f"xmv_{i}" for i in range(1, 12)]),
}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("kind", choices=sorted(SHAPES))
    parser.add_argument("out", type=Path)
    args = parser.parse_args()

    rows, interval, columns = SHAPES[args.kind]
    # One seed for both kinds, drawn in the same order as the original check, so the reference
    # values in the README stay reproducible.
    rng = random.Random(0)
    if args.kind == "omega":
        # The reference file was written after a TEP file from the same generator: burn the
        # draws the TEP file consumed so the omega values match the documented ones.
        for _ in range(SHAPES["tep"][0] * len(SHAPES["tep"][2])):
            rng.gauss(0, 1)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        f.write("timestamp," + ",".join(columns) + "\n")
        for r in range(rows):
            ts = START + r * interval
            stamp = f"{ts:.2f}" if interval < 1 else f"{ts}"
            f.write(stamp + "," + ",".join(f"{rng.gauss(0, 1):.5f}" for _ in columns) + "\n")
    print(f"wrote {args.out}: {rows} rows x {len(columns)} columns ({args.kind})")


if __name__ == "__main__":
    main()
