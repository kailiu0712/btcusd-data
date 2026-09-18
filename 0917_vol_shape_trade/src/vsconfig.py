"""
Configuration for the volatility / book-shape / trade-volume comparison.

Scope is deliberately narrow: three stylized facts, four datasets, one
methodology applied identically to all of them.  Everything that could differ
between datasets and change a number is named here rather than buried in the
measurement code, so the comparison is auditable.

Clock convention
----------------
**Exchange timestamps throughout, UTC.**  The two feeds express that clock
differently and the difference matters:

* Kraken L3 has a per-row ``exchange_timestamp``.  The reconstruction kernel
  keeps a running maximum of it over applied book rows (exchange timestamps
  reverse on ~0.2% of rows), and that running maximum is the exchange time of a
  packet-boundary book state.  That is the clock used for every Kraken book
  observation.
* Coinbase L2 has ``event_time`` per message, which is the exchange time of the
  update or of the trade.  It is monotone in receipt order on 99.95% of rows.

Receipt time is used for one thing only, on Kraken: deciding *where* to place
the 1 s book-shape sampling instants, because packet boundaries are defined by
``received_at_ns``.  The sample itself is stamped with the kernel's exchange
clock.  Receipt-to-exchange jitter is milliseconds against a 1 s grid.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
FIG_DIR = ROOT / "figures"
TAB_DIR = ROOT / "tables"
LOG_DIR = ROOT / "logs"
CACHE_DIR = ROOT / "cache"

#: The shared reconstruction kernel lives one level up.  It is imported, never
#: modified: this module owns no book-reconstruction logic of its own.
SF_ROOT = ROOT.parent
if str(SF_ROOT) not in sys.path:
    sys.path.insert(0, str(SF_ROOT))


# ---------------------------------------------------------------------------
# Datasets
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Dataset:
    key: str                 # kraken_btc, coinbase_sol, ...
    exchange: str            # Kraken | Coinbase
    asset: str               # BTC/USD | SOL/USD
    unit: str                # BTC | SOL - size unit, never mixed across assets
    feed: str                # L3 | L2
    dates: tuple[str, ...]   # evaluation dates, UTC
    warmup_date: str | None  # fed through the book, never measured
    files: tuple[str, ...]   # evaluation-day files, in order
    warmup_file: str | None
    tick_size: float         # USD
    max_levels: int          # levels the feed actually publishes per side
    santafe_L: int           # Extended Santa Fe hyperparameter, in ticks
    label: str
    colour: str

    @property
    def is_l3(self) -> bool:
        return self.feed == "L3"


KRAKEN_DATES = ("2026-08-05", "2026-08-06", "2026-08-07")
COINBASE_DATES = ("2026-08-24", "2026-08-25", "2026-08-26")

DATASETS: tuple[Dataset, ...] = (
    Dataset(
        key="kraken_btc", exchange="Kraken", asset="BTC/USD", unit="BTC", feed="L3",
        dates=KRAKEN_DATES, warmup_date="2026-08-04",
        files=tuple(f"Kraken_btc_{d}.parquet" for d in KRAKEN_DATES),
        warmup_file="Kraken_btc_2026-08-04.parquet",
        # Every observed price is an exact multiple of 0.1 USD.
        tick_size=0.1, max_levels=100,
        santafe_L=400,   # 90% of resting size is inside 375 ticks and the 100-level window reaches 614+
        label="Kraken BTC/USD (L3)", colour="#2A78D6",
    ),
    Dataset(
        key="kraken_sol", exchange="Kraken", asset="SOL/USD", unit="SOL", feed="L3",
        dates=KRAKEN_DATES, warmup_date="2026-08-04",
        files=tuple(f"Kraken_sol_{d}.parquet" for d in KRAKEN_DATES),
        warmup_file="Kraken_sol_2026-08-04.parquet",
        # SOL trades near 75 USD; the grid is 0.01 USD.
        tick_size=0.01, max_levels=100,
        santafe_L=100,   # 90% inside 87 ticks, window 124+
        label="Kraken SOL/USD (L3)", colour="#DE6C06",
    ),
    Dataset(
        key="coinbase_btc", exchange="Coinbase", asset="BTC/USD", unit="BTC", feed="L2",
        dates=COINBASE_DATES, warmup_date=None,
        files=tuple(f"Coinbase_BTC_USD_{d}.parquet" for d in COINBASE_DATES),
        warmup_file=None,
        tick_size=0.01, max_levels=10,
        santafe_L=350,   # 90% inside 349 ticks, window 379+ at the 10th percentile
        label="Coinbase BTC/USD (L2)", colour="#0E9E6E",
    ),
    Dataset(
        key="coinbase_sol", exchange="Coinbase", asset="SOL/USD", unit="SOL", feed="L2",
        dates=COINBASE_DATES, warmup_date=None,
        files=tuple(f"Coinbase_SOL_USD_{d}.parquet" for d in COINBASE_DATES),
        warmup_file=None,
        tick_size=0.01, max_levels=10,
        santafe_L=10,   # the ten published levels reach only 9 ticks - this is a hard ceiling, not a choice
        label="Coinbase SOL/USD (L2)", colour="#B5179E",
    ),
)

BY_KEY = {d.key: d for d in DATASETS}

#: The four series colours above are assigned in fixed order and never cycled.
#: They were checked against the standard colour-vision gates - OKLab Delta E
#: x100 over *all* pairs (these charts overlay four series, so any pair can end
#: up adjacent), under Machado-Oliveira-Fernandes severity-1.0 protan/deutan
#: simulation - and clear them: worst pair dE 8.7, normal-vision worst 21.9,
#: every colour >= 3:1 against a light surface.  Matplotlib's own default cycle
#: does not: its green and orange are dE 0.7 apart under protanopia, i.e.
#: indistinguishable, which is why it is not used here.
#: Side is never carried by colour alone - bids and asks are separated by
#: position and by direct labels.


# ---------------------------------------------------------------------------
# Kraken reconstruction parameters
# ---------------------------------------------------------------------------
# These mirror the validated settings in ``Stylized facts/config.py``.  They are
# restated (not imported wholesale) because ``TICK_SIZE`` there is BTC-specific
# and SOL needs a different grid; everything else is identical on purpose.

#: The feed publishes the top 100 price levels per side - confirmed here: every
#: snapshot block in both the BTC and the SOL files carries exactly 100 distinct
#: levels on each side.  Orders that scroll out of that window are dropped
#: silently, so the reconstruction must evict the worst levels itself.
BOOK_DEPTH_LEVELS = 100
MIN_LEVELS_FOR_VALID_BOOK = 100
REPAIR_CROSSED_BOOK = True
MAX_LEVELS_PER_SIDE = 8192
MAX_LIVE_ORDERS_BITS = 20

#: 2**21 ticks covers 0..209,715 USD at a 0.1 tick (BTC, observed 63.8k-65.5k)
#: and 0..20,971 USD at a 0.01 tick (SOL, observed 71-80).
TICK_SPACE_BITS = 21

READ_BATCH_ROWS = 2_000_000

# Grids the kernel needs but this task does not use.  Kept minimal so the
# per-packet walk stays cheap; they cannot change any number reported here.
VIRTUAL_ORDER_SIZES_BTC: tuple[float, ...] = (1.0,)
DEPTH_BANDS_BPS: tuple[float, ...] = (10.0,)
QUOTE_TAPE_DEPTH_BAND_INDEX = 0
PRE_TRADE_GUARD_MS = 0.0
HIST_BINS = 160
QI_HIST_BINS = 81
GAP_HIST_BINS = 64
RATIO_HIST_BINS = 60
RATIO_HIST_RANGE = (0.02, 200.0)
SPREAD_HIST_RANGE_BPS = (0.005, 200.0)
COST_HIST_RANGE_BPS = (0.005, 2000.0)


def kernel_cfg(ds: Dataset):
    """A config object for ``sfcore.book.BookState`` / ``process_chunk``."""
    import types

    cfg = types.SimpleNamespace()
    for name in (
        "BOOK_DEPTH_LEVELS", "MIN_LEVELS_FOR_VALID_BOOK", "REPAIR_CROSSED_BOOK",
        "MAX_LEVELS_PER_SIDE", "MAX_LIVE_ORDERS_BITS", "TICK_SPACE_BITS",
        "VIRTUAL_ORDER_SIZES_BTC", "DEPTH_BANDS_BPS", "QUOTE_TAPE_DEPTH_BAND_INDEX",
        "PRE_TRADE_GUARD_MS", "HIST_BINS", "QI_HIST_BINS", "GAP_HIST_BINS",
        "RATIO_HIST_BINS", "RATIO_HIST_RANGE", "SPREAD_HIST_RANGE_BPS",
        "COST_HIST_RANGE_BPS",
    ):
        setattr(cfg, name, globals()[name])
    cfg.TICK_SIZE = ds.tick_size
    return cfg


# ---------------------------------------------------------------------------
# Measurement parameters, shared by all four datasets
# ---------------------------------------------------------------------------

#: Test 1: book shape is sampled on a clock grid, not per event.  A per-event
#: average would weight a millisecond of frantic quoting the same as a quiet
#: second, which is not what "average displayed size" should mean.
SHAPE_SAMPLE_S = 1.0
SHAPE_TOP_N = 20              # Kraken; Coinbase is capped at its feed depth

#: The book shape is also measured on an **event clock**, for comparison: every
#: observable book state counts once, however long or briefly it held.  That is
#: a different quantity, not a second estimate of the same one - see
#: ``logs/shape_weighting.txt``, where the two differ by -15% to +16% on the
#: headline level-10/level-1 ratio.
#:
#: The unit of "one event" is whatever the feed's unit of book evaluation is:
#: a **packet close** on Kraken L3 (the kernel's own unit), a **row** on
#: Coinbase L2 (the collector materialises its book once per row).
#:
#: Events are subsampled systematically - every N-th - rather than taken whole,
#: for two reasons: 22 M packet states per Kraken asset will not fit in memory
#: at 40 floats each, and matching the time clock's sample count is what makes
#: the two comparable at equal precision.  N is derived from the raw row count,
#: which parquet metadata gives before the pass, so no extra read is needed.
#: Rows over-count packets on Kraken (about 1.5 rows per packet), so the
#: realised sample count lands under the target rather than over; it is reported
#: per dataset in the audit.
EVENT_SAMPLE_TARGET = 300_000

#: Test 2: mid-price grid.  0.05 s, not 0.1 s: tau = 0.25 s is one of the
#: required horizons and is not a multiple of 0.1, so a 0.1 s grid could only
#: reach it by rounding the horizon.  At 0.05 s every required tau is an exact
#: integer number of grid steps (2, 5, 10, 20, 40, 100, 200, 400, 600).
MID_GRID_S = 0.05
TAUS_S = (0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 30.0)
PRIMARY_TAU_S = 1.0

#: Feed-gap rule.  A gap is a stretch in which the feed sent **no message at
#: all** - not a stretch in which the price did not move.
#:
#: The threshold cannot be one fixed number of seconds, because these four
#: feeds differ by 35x in message rate: Kraken BTC sends 125 book messages a
#: second, Coinbase SOL 3.6 messages a second of any kind.  Five seconds of
#: silence on the first is an outage; on the second it is a quiet Tuesday
#: morning.  Measured 99.99th-percentile inter-message times are 0.95 s, 2.24 s,
#: 1.51 s and 12.6 s respectively - an order of magnitude apart.
#:
#: So the threshold is relative to each feed's own arrival process: silence is
#: an outage once it exceeds ``GAP_RATE_MULT`` times that feed's
#: ``GAP_RATE_QUANTILE`` inter-message time, with a floor of ``GAP_MIN_S``.  A
#: silence ten times longer than the feed's own one-in-ten-thousand quiet spell
#: is not that feed being quiet.
#:
#: This matters in both directions.  Treating quiet as missing would have
#: dropped 35% of the Coinbase SOL sample - and it is the *calmest* 35%, so it
#: would have biased volatility and volume per second up together.  Treating an
#: outage as quiet would let a 16-minute hole become a single 1-second return.
GAP_MIN_S = 5.0
GAP_RATE_QUANTILE = 0.9999
GAP_RATE_MULT = 10.0

#: Test 3: trade volume is binned on the clock.
VOLUME_BIN_S = 1.0

#: Daily volatility, for simulator tuning.  Realized volatility from
#: non-overlapping intraday returns: sum the squared returns inside a UTC day
#: and take the root.  No sqrt-t extrapolation is involved, which matters here
#: because sigma(tau) was measured and is *not* flat - scaling a 1 s number up
#: to a day would inherit that error over five decades of time.
#:
#: 5 minutes is the headline interval: long enough to be clear of the
#: microstructure effects that move sigma(tau) below ~30 s, short enough to
#: leave 288 returns a day. The others are computed too, so the sensitivity to
#: that choice is visible rather than assumed away.
DAILY_VOL_INTERVALS_S = (60.0, 300.0, 900.0)
DAILY_VOL_HEADLINE_S = 300.0

UNIT_LABEL = {"BTC": "BTC", "SOL": "SOL"}


def ns_of_date(date: str) -> int:
    import pandas as pd

    return int(pd.Timestamp(date, tz="UTC").value)


def day_bounds_ns(dates: tuple[str, ...]) -> tuple[int, int]:
    """[start of first date, start of day after last date) in ns."""
    import pandas as pd

    lo = int(pd.Timestamp(dates[0], tz="UTC").value)
    hi = int((pd.Timestamp(dates[-1], tz="UTC") + pd.Timedelta(days=1)).value)
    return lo, hi
