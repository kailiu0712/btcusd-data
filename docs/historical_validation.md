# Historical data validation (B)

**Question.** Can the recorded Kraken level-3 event stream be replayed through
the order-book reconstruction and through the CALM exchange, and do the
reconstructed quotes, depth, snapshots and trades agree with the recorded
ones?

**Answer, SOL/USD 2026-08-04 (3.02 M events, 24 h; 2.07 M after the first
snapshot).** Yes. Fed the same events, the CALM exchange tracks the
reference reconstruction exactly (100 % best bid/ask and spread, 0 order
mismatches over 34.4 M order comparisons at 51 959 one-second
checkpoints). When the historical trades are re-submitted as market
orders, the matching engine reproduces Kraken's fills at the same prices in
99.8 % of sweeps, the same quantity in 100 %, and hits the same maker
orders in 99.2 %. At the three Kraken snapshots the best bid, best ask and
spread agree 100 %; 14 % of orders inside the snapshot window differ, which
is what a 3–4 s reconnect gap costs at 35 events/s.

The earlier 2026-07-04 file (the first collection run, now retired by Kai)
reconnects 168 times with 54–117 s of silence each; it gave the same engine
results but its snapshot comparison measured data loss, not the pipeline.

## 1. The data

`KrakenProcessed/SOL_USD/<date>.parquet`, one row per websocket message
(see `tests/history_replay/kraken_l3.py` for the full column description).

| event_type | 2026-08-04           | 2026-07-04              | meaning                                                                                      |
| ---------- | -------------------- | ----------------------- | -------------------------------------------------------------------------------------------- |
| snapshot   | 2 190 rows, 4 blocks | 99 357 rows, 168 blocks | the full book, top 100 price levels per side, sent after each (re)connection                 |
| add        | 1 521 607            | 192 232                 | an order entered the 100-level window (new, or re-entered after a price move)                |
| modify     | 24 692               | 2 338                   | remaining quantity changed (partial fill or amendment); `qty` is the new absolute quantity   |
| delete     | 1 462 333            | 179 819                 | an order was cancelled or fully filled (`qty = 0`), or price-amended (delete + add, same id) |
| trade      | 13 486               | 6 330                   | trade channel: taker side, price, qty, `trade_id`, `ord_type`                                |

Facts established from the files and used by the replay:

* both channels are monotonic in `exchange_timestamp` (0 out-of-order rows)
  but lag each other in receive order (book-channel lag p99 3 s on 08-04,
  35 s on 07-04); the replay therefore **sorts by exchange time**;
* within one exchange timestamp Kraken lists the resting remainder of a
  marketable order (`add`) before the maker it consumed (`delete`); the
  loader applies reductions before adds, otherwise adds would cross the book;
* a price amendment is `delete` + `add` with the same order id and a new
  `event_timestamp`; a **window re-entry** is an `add` with the *original*
  `event_timestamp` (3.7 % of adds on 08-04, all at levels 51–100);
* Kraken sends **no delete when an order leaves the 100-level window**, so a
  reconstructed book keeps deeper orders than the next snapshot shows;
* the trade channel **re-sends recent trades on every resubscribe**: 250 of
  13 486 trade rows on 08-04 are duplicates of an earlier `trade_id`
  (median 3.5 min apart); the loader keeps the first copy;
* a day file is cut at midnight, so it opens mid-session with no snapshot
  (08-04: first snapshot at 09:10 UTC); events before the first snapshot are
  skipped by default (`before_first_snapshot` counter);
* quantities have up to 8 decimals (SOL lot = 1e-8).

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

| comparison                                   | when                                   | what it tests                                              |
| -------------------------------------------- | -------------------------------------- | ---------------------------------------------------------- |
| exchange vs reference                        | every second                           | the exchange's message handling and book (engine pipeline) |
| exchange / reference vs Kraken snapshot      | each snapshot block, before re-syncing | the whole chain data → book, limited by feed gaps          |
| exchange fills vs Kraken trades (taker mode) | each sweep                             | the matching engine on real order flow                     |

**Taker mode.** Consecutive same-side trades within 5 ms form a *sweep*.
The sweep's total quantity is submitted as one market order from a separate
agent; the maker-side `modify`/`delete` rows Kraken published for that
sweep (same price, same microsecond or the next) are skipped, so the engine
decides who fills. We then compare the set of fill prices, total quantity,
VWAP and the identities of the maker orders with Kraken's.

**Keeping FIFO honest.** Two feed properties would otherwise corrupt queue
priority in the exchange: a window re-entry is published long after it was
placed but sits ahead of younger orders at its price, so the mirror
re-submits the younger orders behind it (`requeued_for_priority`); and in
taker mode, when the engine fills a different order than Kraken did, the
maker events Kraken published are used to enforce the feed's post-trade
state (`reconciled_cancel`, `reconciled_replace`) instead of leaving a ghost
order. Both are counted, not hidden.

**Re-sync.** At each snapshot both books are compared with it (inside the
snapshot's 100-level price window) and rebuilt from it, oldest order first,
so FIFO priority is restored from `event_timestamp`.

## 3. Metrics (definitions in `tests/history_replay/metrics.py`)

| requested metric                         | implemented as                                                                                                                             |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| best bid and ask agreement               | share of checkpoints with equal best prices; mean \|Δ\| in ticks                                                                           |
| spread reconstruction error              | share with equal spread; mean \|Δspread\| in ticks                                                                                         |
| depth error by price level               | for levels 1–10 per side: price agreement, and size error (abs units, relative) *at the reference's price*                                 |
| trade price and quantity agreement       | mirror: trade price == exchange best opposite quote; taker: same fill-price set, same total quantity, VWAP error, maker identity agreement |
| book-snapshot mismatch rate              | (orders only in one book + orders with different price/qty) / orders in the reference                                                      |
| missing, duplicated, out-of-order events | `*_unknown`, `add_duplicate`, `add_replace`, out-of-order timestamp counts per channel, feed gap before each snapshot                      |
| rejected / unprocessed events            | `rejected_cross`, `rejected_increment`, `trade_unmatched`                                                                                  |

## 4. Results

`uv run python -m tests.history_replay.run_replay <file> [--mode taker]`;
the full day takes about 60 s per mode (35–50 k events/s) with the exchange's orderbook recording off (ExchangeMirror passes book_levels=None, see section 6).

### 4.1 Engine pipeline: exchange vs reference book, every second

|                                  | 08-04 full day, 51 959 checkpoints | 08-04 fixture slice (17:15–18:50), 5 400 checkpoints | 07-04, 10 146 checkpoints |
| -------------------------------- | ---------------------------------- | ---------------------------------------------------- | ------------------------- |
| best bid / ask agreement, mirror | 100 % / 100 %                      | 100 % / 100 %                                        | 100 % / 100 %             |
| order mismatch rate, mirror      | 0.000 % (0 of 34.4 M)              | 0.000 %                                              | 0.000 %                   |
| best bid / ask agreement, taker  | 99.94 % / 99.94 %                  | 99.91 % / 99.93 %                                    | 99.87 %                   |
| order mismatch rate, taker       | 0.010 %                            | 0.026 %                                              | 0.011 %                   |
| rejected adds (would cross)      | 0                                  | 0                                                    | 0                         |

Mirror mode is exact on every file: every book event produced the same
book in the exchange as in the reference. The small taker-mode residue is
the 1 % of sweeps below where the engine's fill differed from Kraken's.

### 4.2 Matching engine on real order flow (taker mode)

|                                                                       | 08-04 full day | 08-04 fixture slice | 07-04   |
| --------------------------------------------------------------------- | -------------- | ------------------- | ------- |
| historical trades (after the first snapshot, duplicates dropped)      | 8 576          | 1 043               | 6 330   |
| sweeps executed                                                       | 5 914          | 715                 | 1 685   |
| price agreement — same set of fill prices                             | **99.83 %**    | 98.74 %             | 98.93 % |
| quantity agreement — same total filled                                | **100 %**      | 100 %               | 100 %   |
| VWAP error (ticks)                                                    | 0.003          | 0.026               | 0.012   |
| maker identity agreement — the engine filled the orders Kraken filled | **99.21 %**    | 98.45 %             | 99.68 % |
| trade price == exchange best opposite quote                           | 100 %          | 100 %               | 98.5 %  |
| sweeps where Kraken's maker state had to be enforced afterwards       | 411 (7 %)      | 97 (14 %)           | —       |

Where the engine and Kraken disagree on the maker, the cause is visible in
the feed: the maker Kraken filled had been *modified* (partial fill or
amendment) and kept its queue position, while the exchange — having no
amend — had moved it to the back of the queue. The 17:15–18:50 slice is a
busy hour with more partial fills, hence the lower score.

### 4.3 Data pipeline: reconstruction vs Kraken snapshots

|                                                               | 08-04 (3 checkpoints)  | 07-04 (167 checkpoints)           |
| ------------------------------------------------------------- | ---------------------- | --------------------------------- |
| book-channel silence before the snapshot, median / max        | 3.1 s / 4.3 s          | 92.7 s / 116.7 s                  |
| best bid / ask agreement                                      | 100 % / 100 %          | 10.2 %                            |
| spread agreement                                              | 100 %                  | 77.2 %                            |
| order mismatch rate inside the snapshot window                | 14.3 %                 | 69.1 %                            |
| of which: only in our book / only in snapshot / different qty | 128 / 92 / 29 of 1 742 | 30 450 / 29 082 / 8 701 of 98 758 |

These numbers are identical for the exchange and the reference book, which
is the point: whatever is lost is lost before either book sees it. On 08-04
a reconnect costs 3–4 s of events (≈ 100–150 events) and the top of book
survives it; on 07-04 nothing survives.

### 4.4 Event quality (08-04, after the first snapshot)

| counter                                                   | value                                |
| --------------------------------------------------------- | ------------------------------------ |
| out-of-order timestamps                                   | 0 (book), 0 (trade)                  |
| duplicate trade rows dropped                              | 250 (97 in the fixture slice)        |
| adds that are window re-entries (old `event_timestamp`)   | 38 477 (3.7 %), all at levels 51–100 |
| exact duplicate adds (same live id, same price and qty)   | 38 060                               |
| adds replacing a live id without a delete                 | 89                                   |
| modify / delete for an unknown id                         | 56 / 0                               |
| modifies emulated as cancel + replace                     | 10 234 (taker) / 15 433 (mirror)     |
| younger orders re-queued behind a re-entering older order | 30 157                               |
| adds rejected (would cross / off grid)                    | 0 / 0                                |

## 5. Findings for the team

1. **The exchange passes.** Book handling is exact (mirror mode: zero
   mismatches on 34 M order comparisons) and the matching engine reproduces
   real Kraken fills — price 99.8 %, quantity 100 %, maker identity 99.2 % —
   on a clean 24-hour day. `tests/test_history_replay.py` asserts this on
   synthetic feeds and on the 95-minute fixture slice.
2. **No amend is the one measurable gap.** Kraken keeps queue priority on a
   size decrease; the exchange has to cancel + replace, which moves the order
   back. On 08-04 that explains the 0.8 % of sweeps whose maker differs
   (411 enforced reconciliations). A `ModifyOrderMsg` would close it.
3. **Increment check.** The absolute tolerance rejects large sizes at lot
   1e-8 unless the caller builds the float exactly; a relative tolerance or
   integer lots on the wire is the fix (`exchange_rules.md` §1).
4. **For Kai — three feed properties any consumer must handle:**
   (a) the trade channel re-sends recent trades on every resubscribe
   (250 duplicate `trade_id`s on 08-04) — deduplicate by `trade_id`;
   (b) `add` rows with `exchange_timestamp − event_timestamp > 1 ms` are old
   orders re-entering the 100-level window, not arrivals — on 08-04 they are
   3.7 % of adds but 78 % of the adds at levels 51–100, so a λ estimate that
   counts them overstates deep-level arrival rates by 4.6× (4.2× on 07-04)
   while levels 0–50 are unaffected;
   (c) the 07-04 file reconnects 168 times and should not be used — the
   August files reconnect 3 times a day.
5. **Day files start mid-session.** The first snapshot of 08-04 arrives at
   09:10 UTC; 954 k events before it cannot be replayed against a known book.
   If the collector wrote the subscription snapshot at the top of every day
   file (or the previous day's closing book), the whole day would be usable.

## 6. How to run

```bash
git lfs pull                                   # fetches the fixture day (14.7 MB)
uv sync --dev                                  # pyarrow (parquet) and matplotlib (charts)

# the fixture slice, mirror mode (book handling), report in reports/replay/SOL_USD_2026-08-04_1715-1850/
uv run python -m tests.history_replay.run_replay tests/fixtures/kraken_l3/SOL_USD_2026-08-04_1715-1850.parquet

# matching-engine test against real trades
uv run python -m tests.history_replay.run_replay tests/fixtures/kraken_l3/SOL_USD_2026-08-04_1715-1850.parquet --mode taker --out reports/replay_taker

# other days (not committed; data/ is git-ignored)
uv run python -m tests.history_replay.run_replay data/*.parquet --mode taker

# pytest: 6 synthetic-feed tests + 3 tests on the fixture day (~30 s)
uv run pytest tests/test_history_replay.py
```

The replay builds its `Exchange` with `book_levels=None`, i.e. without the
LOBSTER orderbook file: it already compares the exchange with the reference
book every second, and one row per event would roughly halve the throughput
and hold on the order of 100 MB for a day of this size (`components.md` §3b).

Outputs per day: `report.md`, `metrics.json`, `1_quote_drift.png`
(exchange vs reference every second), `2_depth_error.png`,
`3_trade_at_best.png`. The fixture (95 minutes of 2026-08-04 containing
two snapshot blocks, 9.6 MB) lives in `tests/fixtures/kraken_l3/` under git
LFS; full days go under `data/`, which is git-ignored.
