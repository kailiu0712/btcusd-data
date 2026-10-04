"""Command line: replay one (or many) Kraken L3 day files through the exchange.

    uv run python -m tests.history_replay.run_replay data/2026-08-04.parquet --out reports/replay
    uv run python -m tests.history_replay.run_replay data/*.parquet --mode taker --out reports/replay_taker

Outputs per file: <out>/<file stem>/report.md and metrics.json.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from tests.history_replay.kraken_l3 import feed_order_stats, load_day
from tests.history_replay.metrics import summarize, to_markdown, write_report
from tests.history_replay.replay import run_replay


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="Kraken L3 parquet file(s)")
    ap.add_argument("--mode", choices=["mirror", "taker"], default="mirror")
    ap.add_argument("--out", default="reports/replay")
    a = ap.parse_args(argv)

    for f in a.files:
        t = load_day(f)
        print(f"{Path(f).name}: {t.n:,} events, replaying ({a.mode}) ...", flush=True)
        s = summarize(run_replay(t, mode=a.mode), feed_order_stats(t))
        out = Path(a.out) / Path(f).stem
        write_report(s, out)
        print(to_markdown(s))
        print(f"written to {out}/")


if __name__ == "__main__":
    main()
