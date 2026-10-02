# Historical data validation (B)

**Question.** Can the recorded Kraken level-3 event stream be replayed through
the order-book reconstruction and through the CALM exchange, and do the
reconstructed quotes, depth, snapshots and trades agree with the recorded
ones?

**Answer for SOL/USD 2026-07-04 (480 076 events, 7.1 h).** Yes for the
exchange: fed the same events, the CALM exchange tracks the reference
reconstruction exactly (100 % best bid/ask, 0 order mismatches, 10 146
one-second checkpoints) and, when the historical trades are re-submitted as
market orders, it reproduces Kraken's fills at the same prices in 98.9 % of
sweeps, the same quantity in 100 %, and hits the same maker orders in 99.7 %.
The recorded data itself has a problem: the collector reconnected 168 times
and the book channel is silent for 54–117 s before every snapshot, so the
snapshots cannot be reproduced from the events (69 % order mismatch) and
the comparison against snapshots measures data loss, not the pipeline.

## 1. The data

`KrakenProcessed/SOL_USD/<date>.parquet`, one row per websocket message
(see `tests/history_replay/kraken_l3.py` for the full column description).

| event_type | rows | meaning |
|---|---|---|
| snapshot | 99 357 (168 blocks) | the full book, top 100 price levels per side, after each (re)connection |
| add | 192 232 | an order entered the 100-level window (new, or re-entered after a price move) |
| modify | 2 338 | an order's remaining quantity changed (partial fill or amendment); `qty` is the new absolute quantity |
| delete | 179 819 | an order left the window (cancel, full fill with `qty = 0`, price amendment, or window shift) |
| trade | 6 330 | from the trade channel: taker side, price, qty, `trade_id`, `ord_type` |

Facts established from the file and used by the replay:

* both channels are monotonic in `exchange_timestamp` (0 out-of-order rows)
  but lag each other in receive order (book channel lag p50 0.4 s, p99 35 s);
  the replay therefore **sorts by exchange time**;
* within one exchange timestamp Kraken lists the resting remainder of a
  marketable order (`add`) before the maker it consumed (`delete`); the
  loader applies reductions before adds, otherwise 15 adds per hour would
  cross the book;
* a price amendment is `delete` + `add` with the same order id;
  53 820 "duplicate" add ids on the day are these and window re-entries,
  not data errors; only 11 013 adds are exact duplicates of a live order;
* quantities have up to 8 decimals (SOL lot = 1e-8); 23 modifies refer to
  orders never seen (placed outside the window).

## 2. Method

Two books run side by side on the same event stream
(`tests/history_replay/replay.py`):

* **reference book** (`tests/history_replay/refbook.py`) — a plain dict-based
  reconstruction that applies the feed literally. It is the
  *order-book-reconstruction* stage.
* **exchange mirror** — the real `Exchange` driven by messages:
  `add → LimitOrderMsg(post_only=True)`, `delete → CancelOrderMsg`,
  `modify → cancel + new LimitOrderMsg` (the exchange has no amend). It is
  the *exchange-data-pipeline* stage.

Three comparisons:

| comparison | when | what it tests |
|---|---|---|
| exchange vs reference | every second | the exchange's message handling and book (engine pipeline) |
| exchange / reference vs Kraken snapshot | each snapshot block, before re-syncing | the whole chain data → book, limited by feed gaps |
| exchange fills vs Kraken trades (taker mode) | each sweep | the matching engine on real order flow |

**Taker mode.** Consecutive same-side trades within 5 ms form a *sweep*.
The sweep's total quantity is submitted as one market order from a separate
agent; the maker-side `modify`/`delete` rows Kraken published for that
sweep (same price, same microsecond or the next) are skipped, so the engine
decides who fills. We then compare the set of fill prices, total quantity,
VWAP and the identities of the maker orders with Kraken's.

**Re-sync.** At each snapshot both books are compared with it and rebuilt
from it (oldest order first, so FIFO priority is restored from
`event_timestamp`).

## 3. Metrics (definitions in `tests/history_replay/metrics.py`)

| requested metric | implemented as |
|---|---|
| best bid and ask agreement | share of checkpoints with equal best prices; mean \|Δ\| in ticks |
| spread reconstruction error | share with equal spread; mean \|Δspread\| in ticks |
| depth error by price level | for levels 1–10 per side: price agreement, and size error (abs units, relative) *at the reference's price* |
| trade price and quantity agreement | mirror: trade price == exchange best opposite quote; taker: same fill-price set, same total quantity, VWAP error, maker identity agreement |
| book-snapshot mismatch rate | (orders only in one book + orders with different price/qty) / orders in the reference |
| missing, duplicated, out-of-order events | `*_unknown`, `add_duplicate`, `add_replace`, out-of-order timestamp counts per channel, feed gap before each snapshot |
| rejected / unprocessed events | `rejected_cross`, `rejected_increment`, `trade_unmatched` |

## 4. Results — SOL/USD 2026-07-04

Run: `python -m validation.run_replay 2026-07-04.parquet [--mode taker]`,
13–14 s per mode (≈ 35 k events/s).

### 4.1 Engine pipeline: exchange vs reference, 10 146 one-second checkpoints

| metric | mirror mode | taker mode |
|---|---|---|
| best bid agreement | 100.00 % | 99.87 % |
| best ask agreement | 100.00 % | 99.87 % |
| spread agreement | 100.00 % | 99.88 % |
| order mismatch rate | 0.000 % | 0.011 % |
| depth levels 1–10, price agreement | 100 % | ≥ 99.86 % |
| depth levels 1–10, size error | 0 | ≤ 0.08 % |
| rejected adds (would cross) | 0 | 81 |

Mirror mode is exact: every one of the 374 389 book events produced the same
book in the exchange as in the reference. Taker mode's 0.13 % comes from
sweeps where the engine's fill differed from Kraken's (next table); the
leftover orders then differ until the next snapshot.

### 4.2 Matching engine on real order flow (taker mode)

| metric | value |
|---|---|
| historical trades | 6 330, of which 3 250 inside feed gaps (excluded) |
| sweeps executed | 1 685 (66 had no maker event in the book channel) |
| price agreement — same set of fill prices | **98.93 %** |
| quantity agreement — same total filled | **100 %** |
| fill ratio | 100 % |
| VWAP error | 0.012 ticks |
| maker identity agreement — the engine filled the orders Kraken filled | **99.68 %** |
| trade price == exchange best opposite quote (per trade) | 98.46 % |

The 1 % of sweeps that differ are sweeps whose maker events straddled the
5 ms grouping window or fell at the edge of a feed gap; in every such case
the engine filled at a *better* price for the taker than Kraken did, because
its book still held orders Kraken had already removed.

### 4.3 Data pipeline: reconstruction vs Kraken snapshots, 167 checkpoints

| metric | value |
|---|---|
| book-channel silence before snapshot, median / max | 92.7 s / 116.7 s |
| best bid / ask agreement | 10.2 % |
| mean best price error | 4.4 ticks |
| spread agreement | 77.2 % |
| order mismatch rate | 69.1 % |

These numbers are identical for the exchange and the reference book, which
is the point: whatever is lost is lost before either book sees it. There is
no snapshot on this day with a gap under one second, so the "clean snapshot"
table in the report is empty.

### 4.4 Event quality

| counter | value |
|---|---|
| out-of-order timestamps | 0 (book), 0 (trade) |
| exact duplicate adds | 11 013 |
| adds replacing a live id (price/qty change without delete) | 29 |
| modify / delete for an unknown id | 23 / 0 |
| modifies emulated as cancel + replace | 2 315 |
| adds rejected (would cross) | 0 mirror / 81 taker |
| adds rejected (off grid) | 0 (after exact float construction, see `exchange_rules.md` §1) |

## 5. Findings for the team

1. **The exchange passes.** Book handling is exact and the matching engine
   reproduces real Kraken fills (price, quantity, maker identity) at 99 %.
   The engine-pipeline tests (`tests/test_history_replay.py`) run in CI on synthetic
   feeds.
2. **The 2026-07-04 file has a collection gap before every snapshot**
   (~60 % of the session has no book updates). Snapshot-based metrics are
   therefore a measure of the collector, not of us. We need a day whose
   snapshots arrive without a preceding gap — the larger files (150–165 MB)
   are the candidates — before the snapshot mismatch rate means anything.
3. **No amend.** Kraken's `modify` keeps queue priority on a size decrease;
   we emulate it with cancel + replace, which moves the order to the back.
   In this file it did not change any fill (maker agreement 99.7 %) because
   modifies are rare (2 338 vs 192 232 adds), but a `ModifyOrderMsg` would
   remove the approximation.
4. **Increment check.** The absolute tolerance rejects large sizes at
   lot 1e-8 unless the caller builds the float exactly; a relative tolerance
   or integer lots on the wire is the fix.
5. **Window re-entries.** 53 820 add rows re-use an id; any consumer of the
   feed (including Kai's rate estimation) must treat an `add` for a live id
   as a move, not a new order, or arrival rates are overstated.

## 6. How to run

```bash
git lfs pull                                   # fetches the fixture day (14.7 MB)
uv sync --dev                                  # pyarrow (parquet); charts need: uv add --dev matplotlib

# the fixture day, mirror mode (book handling), report in reports/replay/SOL_USD_2026-07-04/
uv run python -m tests.history_replay.run_replay tests/fixtures/kraken_l3/SOL_USD_2026-07-04.parquet

# matching-engine test against real trades
uv run python -m tests.history_replay.run_replay tests/fixtures/kraken_l3/SOL_USD_2026-07-04.parquet --mode taker --out reports/replay_taker

# other days (not committed; data/ is git-ignored)
uv run python -m tests.history_replay.run_replay data/*.parquet --mode taker

# pytest: 6 synthetic-feed tests + 3 tests on the fixture day (~30 s)
uv run pytest tests/test_history_replay.py
```

Outputs per day: `report.md`, `metrics.json`, `1_quote_drift.png`
(exchange vs reference every second), `2_depth_error.png`,
`3_trade_at_best.png`. The one fixture day lives in
`tests/fixtures/kraken_l3/` under git LFS; further days go under `data/`,
which is git-ignored.
