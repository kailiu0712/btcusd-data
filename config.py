"""
Hard-coded configuration for the BTC/USD stylized-facts framework.

Everything the framework needs is declared here so a run is fully reproducible
by reading one file.  Nothing is taken from the command line or the
environment: ``run_stylized_facts.py`` can be executed straight from the VS Code
"Run" button.

Sections
--------
1.  Paths and regimes            - what data is read, where results go
2.  Feed semantics               - properties of the Kraken L3 feed itself
3.  Book reconstruction          - the depth-window / repair rules
4.  Measurement grids            - virtual order sizes, price bands, horizons
5.  Fact selection               - which stylized facts are computed
6.  Runtime                      - chunking, progress, smoke-test switch
"""

from __future__ import annotations

from pathlib import Path

# ---------------------------------------------------------------------------
# 1. Paths and regimes
# ---------------------------------------------------------------------------

#: Framework root ("data/Stylized facts").  All other paths hang off this so
#: the entry point is runnable regardless of the working directory VS Code
#: happens to launch it from.
FRAMEWORK_DIR = Path(__file__).resolve().parent
PROJECT_DIR = FRAMEWORK_DIR.parent

#: Directory of daily raw L3 parquet files named "YYYY-MM-DD.parquet".
DATA_DIR = PROJECT_DIR / "Kraken_bitcoin_l3"

#: Root of all generated output (plots, tables).
RESULTS_DIR = FRAMEWORK_DIR / "results"

#: Intermediate per-regime event tapes.  Written once by stage 1 and reused by
#: every stylized-fact module in stage 2, so re-plotting never re-reads the
#: ~160M raw rows.
CACHE_DIR = FRAMEWORK_DIR / "cache"

#: The two regimes to contrast.  Both bounds are inclusive calendar dates.
#:
#: "normal"  - quiet, range-bound week.
#: "stress"  - directional sell-off week.  By 2026-07-31 options positioning
#:             had turned notably bearish (protection against a decline toward
#:             $60k was a prominent trade) while spot sold off into month end.
REGIMES: dict[str, dict[str, str]] = {
    "normal": {
        "start_date": "2026-07-18",
        "end_date": "2026-07-24",
        "label": "Normal (18-24 Jul 2026)",
        "color": "#2C6FBB",
    },
    "stress": {
        "start_date": "2026-07-26",
        "end_date": "2026-08-02",
        "label": "Stress (26 Jul - 2 Aug 2026)",
        "color": "#C0392B",
    },
}

#: Calendar days of raw feed prepended to each regime purely to warm the order
#: book up.  Events from these days update the book but emit no tape rows, so
#: the first measured event of a regime already sees a fully populated book.
#: The raw feed carries no full-depth snapshot at the start of a file, hence a
#: cold start would otherwise bias early depth/spread statistics downwards.
WARMUP_DAYS = 1

# ---------------------------------------------------------------------------
# 2. Feed semantics
#
# These are properties of the Kraken L3 feed that were established empirically.
# `sfcore/validate.py` re-checks every one of them on each run and writes the
# evidence to the feed-diagnostics table.
# ---------------------------------------------------------------------------

#: Price grid.  Every observed price in both regimes is an exact multiple of
#: 0.1 USD, so prices are carried internally as integer ticks.
TICK_SIZE = 0.1

#: Integer tick space is dense and pre-allocated: ticks 0 .. 2**TICK_SPACE_BITS-1.
#: 2**21 ticks at 0.1 USD covers 0 .. 209,715.2 USD.  Observed price range over
#: both regimes is 62,092.3 .. 66,982.8, so this is comfortable.
TICK_SPACE_BITS = 21

#: Rows of the feed sharing one ``received_at_ns`` form a single *packet*: the
#: collector's atomic read.  Book state is only ever evaluated at packet
#: boundaries, never mid-packet, because a marketable order is published as an
#: aggressive ``add`` followed by the ``delete``s of the resting orders it swept
#: - which makes the book transiently crossed *inside* a packet.
#: ``received_at_ns`` is the canonical clock for the whole framework: it is
#: monotone by construction, and it is the only clock shared by the book and
#: trade channels (which are separate exchange subscriptions).
CLOCK_COLUMN = "received_at_ns"

#: Trade rows carry the *aggressor* side: ``side == "buy"`` means a buyer lifted
#: the offer.  Verified on every run by comparing the first fill price of each
#: burst against the pre-trade best bid/ask.
TRADE_SIDE_IS_AGGRESSOR = True

#: Fills are reported on the book channel too - a fully consumed maker order
#: produces a ``delete``, a partially consumed one a ``modify`` with reduced
#: qty.  The book must therefore NOT additionally subtract traded quantity, or
#: every fill would be applied twice.
APPLY_IMPLIED_FILLS = False

#: Extra guard, in milliseconds, subtracted from an aggressive order's exchange
#: timestamp when looking up its pre-trade book state.  The book and trade
#: channels are separate subscriptions, so aligning them on *exchange* time
#: (rather than on collector receipt time) is what makes the pre-trade state
#: genuinely pre-trade; this guard only absorbs same-nanosecond ties.  With
#: exchange-time alignment the aggressor-side consistency check rises from 0.73
#: to 0.99 over the two measured weeks, and the run reports both numbers so the
#: effect stays visible.
PRE_TRADE_GUARD_MS = 0.0

# ---------------------------------------------------------------------------
# 3. Book reconstruction
# ---------------------------------------------------------------------------

#: The feed publishes the top ``BOOK_DEPTH_LEVELS`` *price levels* per side.
#: Snapshot blocks contain exactly 100 distinct price levels per side.
#: An order that scrolls out of that window is silently dropped by the feed -
#: no ``delete`` is sent - so the reconstruction must evict the worst levels
#: itself.  Without this the book accumulates ghosts without bound (the naive
#: reconstruction reaches >3,000 levels and $500 of crossing within 1M rows).
BOOK_DEPTH_LEVELS = 100

#: Safety net for the residual ghosts that eviction cannot catch: an order that
#: is cancelled or filled while outside the window, and that the price later
#: moves back through.  At every packet boundary, while the book is crossed or
#: locked, the touch level that was least recently updated is dropped.  In
#: practice this fires only a handful of times per million packets, but without
#: it a single ghost pins the window and corrupts the book for hours.
REPAIR_CROSSED_BOOK = True

#: A regime's tape rows are only emitted once the book holds this many price
#: levels on *both* sides, i.e. once the depth window is genuinely full.
MIN_LEVELS_FOR_VALID_BOOK = 100

#: Hard capacity guards for the reconstruction (exceeding them raises).
MAX_LEVELS_PER_SIDE = 8192
MAX_LIVE_ORDERS_BITS = 20  # 2**20 order slots

# ---------------------------------------------------------------------------
# 4. Measurement grids
# ---------------------------------------------------------------------------

#: Virtual market-order sizes (BTC) for the instantaneous liquidity-cost curve
#: (stylized fact 5).  Chosen to straddle the visible book, which holds roughly
#: 100 BTC per side across its 100 published levels.
VIRTUAL_ORDER_SIZES_BTC: tuple[float, ...] = (
    0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 25.0, 50.0,
)

#: Price bands (basis points from mid) used for cumulative depth.
DEPTH_BANDS_BPS: tuple[float, ...] = (1.0, 2.0, 5.0, 10.0, 20.0, 50.0)

#: Band whose depth is carried on every quote-tape row (index into
#: ``DEPTH_BANDS_BPS``).  Used by the clock-time resiliency and
#: selective-liquidity analyses.
QUOTE_TAPE_DEPTH_BAND_INDEX = 3  # 10 bps

#: Event-time horizons, in *aggressive orders* (trade bursts), for the trade
#: response function, impact decay and resiliency.
EVENT_HORIZONS: tuple[int, ...] = (
    1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 100, 144, 233, 377, 610, 1000,
)

#: Event-time horizons, in *quote updates*, for order-flow-imbalance response
#: and queue-imbalance predictability.
QUOTE_HORIZONS: tuple[int, ...] = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)

#: Clock-time horizons (seconds) for resiliency and selective-liquidity timing.
#: The literature target is a ~6.3 s spread-recovery time constant on Coinbase
#: BTC/USD (Schnaubelt, Rende & Krauss), so the grid is dense below a minute.
CLOCK_HORIZONS_S: tuple[float, ...] = (
    0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 8.0, 12.0, 20.0, 30.0,
    45.0, 60.0, 90.0, 120.0, 180.0, 300.0,
)

#: Pre-trade clock-time lookback (seconds) for stylized fact 12, which asks
#: whether liquidity improves *before* large trades.  Schnaubelt et al. report
#: an improvement 2-3 minutes ahead, so the window extends to 5 minutes.
PRE_TRADE_LOOKBACK_S: tuple[float, ...] = (
    -300.0, -180.0, -120.0, -60.0, -30.0, -10.0, -5.0, -1.0,
)

#: Maximum lag for autocorrelation estimates (order signs, returns, volatility).
ACF_MAX_LAG_EVENT = 2000
ACF_MAX_LAG_CLOCK = 500

#: Quantile of aggressive-order size above which an order counts as "large"
#: for the resiliency and selective-liquidity studies.
LARGE_TRADE_QUANTILE = 0.99

#: Size quantile bins used when conditioning impact on trade size.
SIZE_QUANTILE_BINS = 10

#: Clock-time bar length (seconds) for the clock-time volatility-clustering
#: check.  Event time is the framework's primary time base; these bars exist
#: only because the volatility-clustering literature quotes minute- and
#: hour-scale exponents, which are inherently clock-time statements.
VOL_BAR_SECONDS: tuple[float, ...] = (1.0, 60.0, 3600.0)

#: Pseudo-metaorder construction (P0-V proxy).  True metaorder labels do not
#: exist in public data, so consecutive same-sign aggressive orders separated
#: by less than ``PSEUDO_METAORDER_GAP_S`` are merged into one "parent".  This
#: is a proxy, not a metaorder identification, and is reported as such.
PSEUDO_METAORDER_GAP_S = 1.0
PSEUDO_METAORDER_MIN_CHILDREN = 2

# Both published proxies, with predeclared parameter/seed sensitivity.
# Analysis only: reads cached tapes, never needs a new L3 book reconstruction.
METAORDER_COMPARISON = {
    "trader_counts": [6, 20],
    "mean_wait_seconds": [5.0, 20.0],
    "mu": 1.5,
    "max_children": 1000,
    "max_target_delay_s": 4.0,  # Algorithm 2's C/phi, NOT adjacent-trade gap
    "seeds": [7, 23, 71],
    "max_quote_age_s": 30.0,
}

#: Histogram resolution for the streaming (all-events) book-state accumulators.
HIST_BINS = 160

#: Resolution of the time-weighted first-gap histogram.  The gap is the tick
#: distance between the best and second-best quote on a side, so it is a small
#: integer; bin i counts a gap of i+1 ticks and the last bin is the overflow.
GAP_HIST_BINS = 64

#: Time-weighted histogram of the *per-instant* ratio gap/spread.  The marginal
#: histograms above cannot give this: E[g/s] is not E[g]/E[s], and the shape of
#: the ratio is a different object from the shape of either leg.  Log-spaced,
#: because the ratio spans two decades either side of one.
RATIO_HIST_BINS = 60
RATIO_HIST_RANGE = (0.02, 200.0)
SPREAD_HIST_RANGE_BPS = (0.005, 200.0)
COST_HIST_RANGE_BPS = (0.005, 2000.0)
QI_HIST_BINS = 81

# ---------------------------------------------------------------------------
# 5. Fact selection
#
# Keys are module names in ``sffacts``.  Set a value to False to skip that fact.
# The priority tags refer to `prioritized_crypto_tca_stylized_facts.md`.
#
# Deliberately NOT implemented, with reasons:
#   * Fact 15 (cross-venue fragmentation / arbitrage) - requires a second
#     venue; this dataset is Kraken-only.
#   * Facts 1-4 as *literal* metaorder studies - require parent-order labels,
#     which public data does not carry.  A clearly-labelled proxy built from
#     runs of same-sign aggressive orders is provided instead
#     (``fact_meta_impact``), in the spirit of the source document's
#     methodological caveat that concave impact should emerge rather than be
#     assumed.
# ---------------------------------------------------------------------------

ENABLED_FACTS: dict[str, bool] = {
    "fact05_liquidity_cost":  True,   # P0-C  instantaneous liquidity-cost curve
    "fact06_spread":          True,   # P0-C  spread distribution + state dependence
    "fact07_resiliency":      True,   # P0-C  liquidity recovery after large trades
    "fact08_ofi":             True,   # P0-C  order-flow imbalance -> price response
    "fact09_response":        True,   # P0-C  trade response function R(l)
    "fact10_sign_memory":     True,   # P0-C  long memory of order signs
    "fact11_diffusion":       True,   # P0-C  persistent flow + diffusive prices
    "fact12_selective":       True,   # P0-C/P1 selective liquidity taking
    "fact13_queue_imbalance": True,   # P1    queue imbalance predictability
    "fact14_volatility":      True,   # P1    volatility clustering
    "fact16_trade_size":      True,   # P1    trade-size distribution
    "fact17_time_of_day":     True,   # P2    24/7 activity structure
    "fact_meta_impact":       True,   # P0-V proxy: concave impact of order runs
    "fact_meta_compare":      True,   # two papers + run, matched order/fill rows

    # Added 2026-09-05 to cover the tests in proxy.ipynb and "Stylied facts
    # ZJ.pdf" that the framework did not already run.  See PROGRESS_RECORD.md
    # for the per-slide / per-cell coverage audit these came from.
    "fact18_return_scaling":  True,   # P0-C  sigma(tau) ~ tau^H          (nb 7, 9)
    "fact19_arrivals":        True,   # P0-C  interarrival + summary stats (ZJ p3)
    "fact20_book_shape":      True,   # P0-C  tick spread, L1 depth, profile (ZJ p5-7)
    "fact08b_ofi_tfi":        True,   # P0-C  clock OFI vs TFI, beta~1/depth (ZJ p8-10)
    "fact08c_realtime_ofi":   True,   # P0-C  real-time OFI 1s-600s; TFI definitions
    "fact09b_conditional_response": True,  # P0-C R(l), R(v,1), R+-(1)   (ZJ p12-14)
    "fact_meta_notebook":     True,   # P0-V  proxy battery x 3 constructions
    "fact22_order_timing":    True,   # P1    fixed-interval / algo-clock search
    "fact22b_clock_periodicity": True,  # P1 same clock in the published conventions

    # Added 2026-09-14 to cover two of the four Santa Fe zero-intelligence
    # validation topics that the framework did not already run.  Topics (i)
    # spread and (iv) response function were already covered by facts 6 and 9.
    "fact21_gap_spread":      True,   # P1  Santa Fe (ii): first gap / spread
    "fact23_signature_plot":  True,   # P1  Santa Fe (iii): volatility + signature
}

# ---------------------------------------------------------------------------
# 6. Runtime
# ---------------------------------------------------------------------------

#: Rows pulled from parquet per batch.  Larger is faster but uses more memory.
READ_BATCH_ROWS = 2_000_000

#: Set to a row count to truncate every daily file - a fast end-to-end smoke
#: test of the whole pipeline.  None = full run.
SMOKE_TEST_ROWS_PER_DAY: int | None = None

#: Re-use cached tapes when present.  Set False to force a full re-ingest.
USE_CACHED_TAPES = True

#: Figure defaults.
FIG_DPI = 150
FIG_FORMAT = "png"
