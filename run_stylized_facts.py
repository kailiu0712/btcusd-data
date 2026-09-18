"""
BTC/USD stylized facts - normal week vs stress week.
=====================================================

ENTRY POINT.  Press Run in VS Code (or ``python "run_stylized_facts.py"``).
There are no command-line arguments: every setting lives in ``config.py``.

What it does
------------
Stage 1  For each regime, stream the raw Kraken L3 feed once, reconstruct the
         order book event by event, and write compact analysis tapes to
         ``cache/<regime>/``.  This is the expensive step (~4-6 minutes per
         week); it is skipped automatically when the tapes are already there
         and ``config.USE_CACHED_TAPES`` is True.

Stage 2  Validate the reconstruction against the exchange's own snapshot
         blocks, then compute each enabled stylized fact and write its figures
         and tables to ``results/<regime>/``.

Finally  Write ``results/SUMMARY.md`` - a normal-vs-stress table of every
         headline number next to its literature target.

Everything measured here uses **all coherent events** in the two weeks.  Nothing
is sub-sampled in time to save computation: the unconditional book-state
distributions are built from time-weighted histograms accumulated at every
packet during the single ingest pass, and the event-time statistics run over
every aggressive order and every top-of-book change.
"""

from __future__ import annotations

import importlib
import sys
import time
import traceback
from pathlib import Path

# Make the framework importable no matter which working directory VS Code
# launches from (the directory name contains a space, so it cannot be a package).
FRAMEWORK_DIR = Path(__file__).resolve().parent
if str(FRAMEWORK_DIR) not in sys.path:
    sys.path.insert(0, str(FRAMEWORK_DIR))

import config as cfg  # noqa: E402
from sfcore import context as ctxmod  # noqa: E402
from sfcore import ingest  # noqa: E402
from sfcore import report as reportmod  # noqa: E402
from sfcore import tapes as tp  # noqa: E402
from sfcore import validate  # noqa: E402

BANNER = "=" * 78


def _print_config() -> None:
    print(BANNER)
    print("BTC/USD stylized facts - normal vs stress week")
    print(BANNER)
    print(f"  raw data          : {cfg.DATA_DIR}")
    print(f"  results           : {cfg.RESULTS_DIR}")
    print(f"  tape cache        : {cfg.CACHE_DIR}")
    for name, spec in cfg.REGIMES.items():
        print(f"  regime {name:<8s}  : {spec['start_date']} .. {spec['end_date']}"
              f"  (+{cfg.WARMUP_DAYS}d book warm-up)")
    print(f"  book depth window : top {cfg.BOOK_DEPTH_LEVELS} price levels per side")
    print(f"  virtual sizes     : {', '.join(f'{s:g}' for s in cfg.VIRTUAL_ORDER_SIZES_BTC)} BTC")
    enabled = [k for k, v in cfg.ENABLED_FACTS.items() if v]
    print(f"  facts enabled     : {len(enabled)} of {len(cfg.ENABLED_FACTS)}")
    if cfg.SMOKE_TEST_ROWS_PER_DAY:
        print(f"  *** SMOKE TEST: only {cfg.SMOKE_TEST_ROWS_PER_DAY:,} rows per day ***")
    print(BANNER)
    print()


def stage_one() -> float:
    """Reconstruct the book and write the tapes for every regime."""
    started = time.perf_counter()
    for name in cfg.REGIMES:
        paths = tp.TapePaths.for_regime(cfg.CACHE_DIR, name)
        if cfg.USE_CACHED_TAPES and paths.all_exist():
            print(f"[1/2] {name:<6} : cached tapes found, skipping ingest "
                  f"(set USE_CACHED_TAPES = False to force a rebuild)")
            continue
        ingest.ingest_regime(cfg, name)
    return time.perf_counter() - started


def stage_two(ctx) -> tuple[list[dict], float]:
    """Validate the reconstruction, then run every enabled stylized fact."""
    started = time.perf_counter()
    results: list[dict] = []

    print()
    print("[2/2] validating the reconstruction ...")
    results.append(validate.run(ctx))

    enabled = [name for name, on in cfg.ENABLED_FACTS.items() if on]
    for i, module_name in enumerate(enabled, start=1):
        label = f"[2/2] fact {i}/{len(enabled)}: {module_name}"
        print(f"{label:<48}", end="", flush=True)
        t0 = time.perf_counter()
        try:
            module = importlib.import_module(f"sffacts.{module_name}")
            results.append(module.run(ctx))
            print(f" done in {time.perf_counter() - t0:5.1f}s")
        except Exception:
            print(" FAILED")
            traceback.print_exc()
    return results, time.perf_counter() - started


def main() -> int:
    _print_config()

    ingest_seconds = stage_one()
    ctx = ctxmod.build_context(cfg)
    results, analysis_seconds = stage_two(ctx)

    summary = reportmod.write_summary(
        ctx, results,
        {"ingest_seconds": ingest_seconds, "analysis_seconds": analysis_seconds},
    )

    n_fig = sum(1 for m in ctx.out.manifest if m["kind"] == "figure")
    n_tab = sum(1 for m in ctx.out.manifest if m["kind"] == "table")
    print()
    print(BANNER)
    print(f"  {len(results)} sections | {n_fig} figures | {n_tab} tables")
    print(f"  ingest {ingest_seconds:.0f}s | analysis {analysis_seconds:.0f}s")
    print(f"  summary : {summary}")
    print(f"  results : {cfg.RESULTS_DIR}")
    print(BANNER)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
