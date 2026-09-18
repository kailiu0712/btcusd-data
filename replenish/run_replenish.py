"""
Entry point for the liquidity-refill / resiliency module.

    python -m replenish.run_replenish [stage ...]

Stages, in dependency order:

    pass1     reconstruct the full Jul 5 - Aug 5 sample, write the tapes
    stress    stress covariates, thresholds, labels and their diagnostics
    shocks    Shock A and Shock B selection, censoring, pass-2 windows
    pass2     second reconstruction, sampling the book after every shock
    tests     Tests 1-6, the controls, and the stress-rule sensitivity
    report    the summary and literature-comparison deliverables

With no arguments every stage runs, skipping the two expensive passes when
their outputs are already cached.  ``--force`` re-runs them anyway.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent
if str(MODULE_DIR.parent) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR.parent))

import config as cfg  # noqa: E402

from replenish import rpconfig as rc  # noqa: E402

ALL_STAGES = ("pass1", "stress", "shocks", "pass2", "tests", "report")


def main(argv: list[str]) -> int:
    force = "--force" in argv
    stages = [a for a in argv if not a.startswith("-")] or list(ALL_STAGES)
    unknown = [s for s in stages if s not in ALL_STAGES]
    if unknown:
        print(f"unknown stage(s): {unknown}; known: {ALL_STAGES}")
        return 2

    rc.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    rc.FIG_DIR.mkdir(parents=True, exist_ok=True)
    rc.TAB_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    if "pass1" in stages:
        from replenish import pass1_sample
        if pass1_sample.outputs_exist() and not force:
            print("[pass1] cached tapes present, skipping (use --force to redo)")
        else:
            pass1_sample.run(cfg)

    if "stress" in stages:
        from replenish import stress
        stress.run(cfg)

    if "shocks" in stages:
        from replenish import shocks
        shocks.run(cfg)

    if "pass2" in stages:
        from replenish import pass2_windows
        if pass2_windows.outputs_exist() and not force:
            print("[pass2] cached samples present, skipping (use --force to redo)")
        else:
            pass2_windows.run(cfg)

    if "tests" in stages:
        from replenish import (t1_depletion, t2_recovery, t3_capacity,
                               t4_lifecycle, t5_newliq, t6_spread, controls,
                               sensitivity)
        for mod in (t1_depletion, t2_recovery, t3_capacity,
                    t4_lifecycle, t5_newliq, t6_spread, controls, sensitivity):
            mod.run(cfg)

    if "report" in stages:
        from replenish import summarize
        summarize.run(cfg)

    print(f"\ntotal {time.perf_counter() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
