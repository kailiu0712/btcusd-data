"""Command line: replay one (or many) Kraken L3 day files through the exchange.

    uv run python -m tests.history_replay.run_replay data/2026-07-04.parquet --out reports/replay
    uv run python -m tests.history_replay.run_replay data/*.parquet --mode taker --out reports/replay_taker

Outputs per file: <out>/<date>/report.md, metrics.json and three PNGs.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.history_replay.kraken_l3 import feed_order_stats, load_day  # noqa: E402
from tests.history_replay.metrics import plot, summarize, to_markdown, write_report  # noqa: E402
from tests.history_replay.replay import run_replay  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="Kraken L3 parquet file(s)")
    ap.add_argument("--mode", choices=["mirror", "taker"], default="mirror")
    ap.add_argument("--tick", type=float, default=0.01)
    ap.add_argument("--lot", type=float, default=1e-8)
    ap.add_argument("--depth", type=int, default=10, help="levels compared per side")
    ap.add_argument("--sample", type=float, default=1.0, help="seconds between exchange-vs-reference samples")
    ap.add_argument("--no-resync", action="store_true", help="do not rebuild the books at each snapshot")
    ap.add_argument("--no-wait-snapshot", action="store_true",
                    help="replay events before the first snapshot on a partial book instead of skipping them")
    ap.add_argument("--limit", type=int, default=None, help="only the first N rows (debugging)")
    ap.add_argument("--out", default="reports/replay")
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)

    for f in a.files:
        t = load_day(f, limit=a.limit)
        print(f"{Path(f).name}: {t.n:,} events, replaying ({a.mode}) ...", flush=True)
        res = run_replay(t, mode=a.mode, tick=a.tick, lot=a.lot, sample_s=a.sample,
                         depth=a.depth, resync=not a.no_resync,
                         wait_for_snapshot=not a.no_wait_snapshot, progress=True)
        s = summarize(res, feed_order_stats(t), depth=a.depth)
        out = Path(a.out) / Path(f).stem
        write_report(s, out)
        if not a.no_plots:
            try:
                plot(res, s, out, depth=a.depth)
            except ImportError:
                print("matplotlib not installed: charts skipped (uv add --dev matplotlib)")
        print(to_markdown(s))
        print(f"written to {out}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
