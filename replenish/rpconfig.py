"""
Configuration for the liquidity-refill / resiliency module.

Everything the module needs is declared here, in the same spirit as the
framework's top-level ``config.py``: one file to read to reproduce a run.
Values that the prompt fixes are marked as such; values the prompt leaves open
are marked with the reason for the choice.

Nothing in this file is tuned against a published number.  The literature
benchmarks live in ``literature.py`` and are only ever *compared* against, never
targeted.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

MODULE_DIR = Path(__file__).resolve().parent
FRAMEWORK_DIR = MODULE_DIR.parent
if str(FRAMEWORK_DIR) not in sys.path:
    sys.path.insert(0, str(FRAMEWORK_DIR))

import config as sfcfg  # noqa: E402  the framework's own configuration

# ---------------------------------------------------------------------------
# 1. Sample and paths
# ---------------------------------------------------------------------------

#: Prompt-specified sample.  Inclusive calendar dates, UTC.
SAMPLE_START = "2026-07-05"
SAMPLE_END = "2026-08-05"

#: Daily files that cannot be read.  ``2026-07-14.parquet`` was written without
#: a parquet footer (the last 61 MB of the file are zeros), so the day is not
#: recoverable and the sample is 31 of the 32 calendar days.  Recorded here
#: rather than silently skipped, and reported in every diagnostics table.
UNREADABLE_DAYS: tuple[str, ...] = ("2026-07-14",)

DATA_DIR = sfcfg.DATA_DIR
CACHE_DIR = MODULE_DIR / "cache"
RESULTS_DIR = MODULE_DIR / "results"
FIG_DIR = RESULTS_DIR / "figures"
TAB_DIR = RESULTS_DIR / "tables"

#: Per-day data-quality gate.  The framework's standing feed-integrity check is
#: aggressor-side consistency: a seller-initiated aggressive order must trade at
#: or below the pre-trade best bid once the book and trade channels are aligned
#: on exchange time.  Over the two previously measured weeks that check passes
#: at 0.99.  Two days in this sample - 2026-07-05 and 2026-07-06, both from an
#: earlier collector batch - come in at 0.905 and 0.870, and they carry a
#: three-fold excess of apparently wide spreads that no other day shows while
#: their depth is if anything above average.  That is a channel-alignment
#: problem, not a market state, and left in it would inflate the stress label on
#: exactly those days.  Days below this bar update the book but contribute no
#: candidates.  The gate is on feed integrity only; it never looks at an
#: outcome, and the per-day figures are reported in full either way.
DATA_QUALITY_MIN_AGREEMENT = 0.95

#: Book reconstruction is cold-started once per contiguous run of daily files.
#: A 100x100 book is reached about 3 minutes into a cold start (measured), so an
#: hour is a wide margin.  Aggressive orders inside a segment's warm-up are
#: dropped from the shock universe but still update the book.
SEGMENT_WARMUP_MINUTES = 60.0

# ---------------------------------------------------------------------------
# 2. Depth bands and clocks
# ---------------------------------------------------------------------------

#: Prompt: 5 bps is the primary band, 10 bps the robustness band, and nothing
#: wider is used as primary.  On this feed the 100-level publication window
#: closes between 10 and 20 bps (depth at 50 bps equals depth at 20 bps in 96%
#: of aggressive orders), so 20 bps and beyond measure the window, not the book.
PRIMARY_BAND_BPS = 5.0
ROBUST_BAND_BPS = 10.0
BANDS_BPS = tuple(sfcfg.DEPTH_BANDS_BPS)          # (1, 2, 5, 10, 20, 50)
PRIMARY_BAND_INDEX = BANDS_BPS.index(PRIMARY_BAND_BPS)
ROBUST_BAND_INDEX = BANDS_BPS.index(ROBUST_BAND_BPS)

#: All alignment is on the exchange clock.  A shock's t- is the newest coherent
#: packet close at or before its exchange timestamp (the framework's pre-trade
#: ring, already validated at 0.99 aggressor-side consistency); its t+ is the
#: first coherent packet close whose applied-book exchange clock is strictly
#: past it.
GUARD_NS = int(sfcfg.PRE_TRADE_GUARD_MS * 1e6)

#: An exchange-time gap between consecutive coherent packet closes longer than
#: this is treated as a feed interruption: measurements are right-censored
#: there and never forward-filled across it.
GAP_NS = int(2e9)

# ---------------------------------------------------------------------------
# 3. Stress definition (endogenous, from Kraken's own state)
# ---------------------------------------------------------------------------

#: Realised-volatility window and return window, seconds.
VOL_WINDOW_S = 60.0
RET_WINDOW_S = 60.0
OFI_WINDOW_S = 10.0

#: Prompt-specified thresholds, all taken over the FULL Jul 5 - Aug 5 sample of
#: candidate aggressive sells, never per regime.
VOL_Q = 0.80
SPREAD_Q = 0.80
DEPTH_Q = 0.20

#: Binary label: stressed if at least this many of the three conditions hold,
#: normal if none hold, intermediate otherwise.
STRESS_MIN_CONDITIONS = 2

#: Continuous score S = z(log sigma) + z(log spread) - z(log depth).
SCORE_NORMAL_MAX_Q = 0.50
SCORE_STRESS_MIN_Q = 0.80
SCORE_EXTREME_MIN_Q = 0.90

#: Calendar-week labels used for VALIDATION ONLY.  They never enter the stress
#: definition; the module tests whether Kraken's own state actually places them
#: where the labels claim.
CALENDAR_WEEKS = {
    "calendar_normal": ("2026-07-18", "2026-07-24"),
    "calendar_stress": ("2026-07-26", "2026-08-02"),
}

#: External narrative labels, also validation only.
EXTERNAL_EVENTS = {
    "whipsaw_29_30_jul": ("2026-07-29", "2026-07-30"),
    "directional_downside_31_jul": ("2026-07-31", "2026-07-31"),
    "thin_participation_3_aug": ("2026-08-03", "2026-08-03"),
}

# ---------------------------------------------------------------------------
# 4. Shock definitions
# ---------------------------------------------------------------------------

#: Shock A: the largest seller-initiated aggressive orders by BTC, selected on a
#: single pooled threshold so the two regimes are not each given their own.
SHOCK_A_QUANTILE = 0.99

#: Shock B: normalised size q = Q / D_5bps(t-), same pooled-threshold rule.
SHOCK_B_QUANTILE = 0.95

#: Minimum depletion for a shock to enter the recovery tests.  Either bound
#: qualifies, as specified.
MIN_DEPLETION_BTC = 0.1
MIN_DEPLETION_FRAC = 0.01

#: Test 6 also reports an all-directions version of Shock A.
SHOCK_A_ALL_QUANTILE = 0.99

# ---------------------------------------------------------------------------
# 5. Horizons
# ---------------------------------------------------------------------------

#: The prompt's Test-1 grid, in seconds after the shock's exchange timestamp.
TEST1_HORIZONS_S: tuple[float, ...] = (
    0.05, 0.10, 0.25, 0.50, 1.0, 2.0, 5.0, 10.0, 30.0,
)

#: The sampling grid actually written by the kernel: the prompt's grid plus
#: log-spaced filler, so the recovery curve is drawn from a dense path rather
#: than nine points.  Recovery *times* are not read off this grid - the kernel
#: records the exact first crossing of each recovery level.
def _horizon_grid() -> np.ndarray:
    filler = np.exp(np.linspace(np.log(0.005), np.log(30.0), 48))
    grid = np.unique(np.round(
        np.concatenate([filler, np.asarray(TEST1_HORIZONS_S)]), 6))
    return grid[grid <= 30.0]


HORIZONS_S: np.ndarray = _horizon_grid()
MAX_HORIZON_S = 30.0

#: The kernel stops following a shock once the elapsed exchange time exceeds
#: MAX_HORIZON_S + this pad.  Without the pad the last horizon, which sits
#: exactly at MAX_HORIZON_S, would only be sampled by a packet landing on that
#: nanosecond and would come back empty.
HORIZON_DEACTIVATE_PAD_S = 1.0

#: A horizon sample is taken at the first coherent packet close at or after the
#: horizon, so it always lands slightly late - a median of about 17 ms late at
#: the 30 s horizon.  A sample later than this is discarded as not describing
#: the horizon it is supposed to.
SAMPLE_LAG_TOLERANCE_S = 1.0

#: Recovery levels for Test 2 (fractions of the depletion).
RECOVERY_LEVELS = (0.50, 0.80, 0.90)
#: Survival probabilities reported at these elapsed times, seconds.
SURVIVAL_REPORT_S = (1.0, 5.0, 10.0, 30.0)

#: Test 3 grid.
CAPACITY_SIZES_BTC = (1.0, 2.0, 5.0, 10.0, 20.0)
CAPACITY_BANDS_BPS = (1.0, 2.0, 5.0, 10.0)
CAPACITY_TARGET = 0.90

#: Test 4: order-flow decomposition window and bin width, seconds.
LIFECYCLE_PRE_S = 5.0
LIFECYCLE_POST_S = 30.0
LIFECYCLE_BIN_S = 0.5

#: Test 5: how long after the shock a new bid order must be posted to enter the
#: study, and the ages at which its original quantity is classified.
NEWLIQ_POST_WINDOW_S = 1.0
NEWLIQ_AGES_S = (0.05, 0.10, 0.50, 1.00)

#: Test 6: Schnaubelt et al. replication window and fit range, seconds.
SPREAD_EVENT_PRE_S = 300.0
SPREAD_EVENT_POST_S = 300.0
SPREAD_GRID_S = 1.0
SPREAD_FIT_MAX_S = 60.0
SPREAD_RECOVERY_TOLERANCES = (0.05, 0.10)

# ---------------------------------------------------------------------------
# 6. Windowed pass-2 emission
# ---------------------------------------------------------------------------

#: Price half-band, in bps around the mid, within which L3 book rows are written
#: to the windowed lifecycle tape.  Wide enough to cover the 10 bps robustness
#: band with room for the mid to drift during a window.
LIFECYCLE_BAND_BPS = 15.0

#: Tests 4 and 5 read the full lifecycle tape, which is the expensive output.
#: Shock A is carried in full.  Shock B is five times larger, so it is carried
#: as a day-stratified uniform random subsample, capped here.  The subsample is
#: drawn on the shock index only - never on any recovery outcome.
LIFECYCLE_SHOCK_B_CAP = 4000
LIFECYCLE_SUBSAMPLE_SEED = 20260913

#: A fill is attributed to a passive delete/modify when the two share a side,
#: a price and an exchange timestamp to within this tolerance.  The book and
#: trade channels are separate subscriptions, so receipt time cannot be used;
#: the matched fraction is reported as a diagnostic.
FILL_MATCH_TOLERANCE_NS = int(1e6)

# ---------------------------------------------------------------------------
# 7. Inference
# ---------------------------------------------------------------------------

#: Confidence intervals come from a cluster bootstrap over calendar days, which
#: is the coarsest dependence the sample can support.
BOOTSTRAP_REPLICATES = 1000
BOOTSTRAP_SEED = 4242
CI_LEVEL = 0.90

#: Shock-size-matched comparison: shocks are binned on log Q and log Q/D_5bps
#: and regimes are compared within bin.
MATCH_BINS = 6

FIG_DPI = sfcfg.FIG_DPI
TICK_SIZE = sfcfg.TICK_SIZE

REGIME_ORDER = ("normal", "intermediate", "stressed")
SCORE_ORDER = ("score_normal", "score_stress", "score_extreme")
REGIME_COLOR = {
    "normal": "#2C6FBB",
    "intermediate": "#888888",
    "stressed": "#C0392B",
    "score_normal": "#2C6FBB",
    "score_stress": "#C0392B",
    "score_extreme": "#7B241C",
    "all": "#333333",
}
