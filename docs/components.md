# Component-level design

One section per component: what it is responsible for, what goes in and
out, what it keeps in memory, what it assumes, how it talks to the others,
and what it cannot do yet. File names are relative to the repository root.
Branch note: the Santa Fe background market (`agent/market_maker.py` with
per-level rates, `pairs/run_pair.py`) lives on `santa-fe-bm-ref`; the
Kraken replay and this documentation live on `chloe`.

```mermaid
flowchart LR
    subgraph Kernel["Kernel  (kernel.py)"]
        Q[(event queue<br/>heap by time, seq)]
        CLK[virtual clock<br/>now]
        LAT[latency_fn<br/>compute_delay]
    end
    EX["Exchange agent<br/>(exchange.py)"]
    MM["Market maker(s)"]
    VT["Value trader"]
    NT["Noise traders"]
    EA["Execution / liquidation agent"]
    REC["Recorder / analytics"]
    TAPE[(LOBSTER tape)]
    BOOK[(LOBSTER orderbook)]
    MM -- LimitOrderMsg / CancelOrderMsg --> Q
    VT -- MarketOrderMsg --> Q
    NT -- MarketOrderMsg --> Q
    EA -- MarketOrderMsg --> Q
    REC -- BookSnapshotRequestMsg --> Q
    Q -- on_message(now, msg) --> EX
    EX -- Accepted / Rejected / Fill / Done / Snapshot --> Q
    Q -- on_message / on_wakeup --> MM & VT & NT & EA & REC
    EX --> TAPE
    EX --> BOOK
```

---

## 1. Simulation kernel — `kernel.py::Kernel`

**Responsibilities.** Own the virtual clock, hold the single priority queue of
future events, deliver each event to the right agent at the right simulated
time, and apply the latency model to every message.

**Inputs.** `n_agents`, optional `latency_fn(sender, recipient) -> timedelta`,
`default_latency`, `default_compute_delay`; then `set_agents(list)` and
`run(start_time, stop_time)`.

**Outputs.** None directly; it drives agents, which produce the tape and logs.

**Internal state.**

| field                  | meaning                                                                                                                 |
| ---------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `_queue: list[Event]`  | min-heap ordered by `(time, seq)`; `seq` is a global counter so equal-time events are FIFO and the run is deterministic |
| `now`                  | the virtual clock; equals the time of the event being processed                                                         |
| `_busy_until[agent]`   | earliest time an agent may process its next event (compute-delay model)                                                 |
| `compute_delay[agent]` | per-agent processing time added after each event                                                                        |
| `_extra_delay`         | scratch delay an agent can add *during* one callback to separate the messages it sends in that callback                 |

**Event time.** The kernel is a discrete-event simulator. Time does not tick;
it jumps from one scheduled event to the next (`self.now = event.time`).
Between events nothing happens. An agent that wants to act at a future time
schedules a *wake-up*; an agent that wants to talk to another agent sends a
*message*, which is delivered at
`now + compute_delay[sender] + extra_delay + delay + latency_fn(sender, recipient)`.
All timestamps are `datetime.datetime`; resolution is 1 µs (`timedelta`).

**Key assumptions.** Agents never touch each other directly, only through
messages (so every interaction has a latency). An agent processes one event
at a time (`_busy_until`): if an event arrives while the agent is still
"busy" from the previous one it is re-queued to `_busy_until`. Wake-ups are
not delayed by latency.

**Interfaces.** The `Agent` protocol: `kernel_start(t)`, `kernel_stop(t)`,
`on_wakeup(t)`, `on_message(t, msg)`. Agents call `send_message`,
`set_wakeup`, `delay`, `set_compute_delay`.

**Known limitations.** Single-threaded pure Python, ~30 k events/s on the
Kraken replay and lower with many agents. No checkpoint/restart. No
notion of "end of day" other than `stop_time`. The latency function is
deterministic unless the caller injects randomness; there is no jitter
model built in.

---

## 2. Virtual clock and latency model — inside `Kernel`

Treated as a component by the sponsor; in the code it is three lines of
`Kernel`, listed separately here so the assumptions are explicit.

| element                 | implementation                                                                                                  | default                     |
| ----------------------- | --------------------------------------------------------------------------------------------------------------- | --------------------------- |
| clock                   | `Kernel.now`, advanced only by the queue                                                                        | starts at `run(start_time)` |
| network latency         | `latency_fn(sender, recipient)`; `main.py` uses a constant 1 ms both ways                                       | 0                           |
| compute delay           | `compute_delay[agent]`, applied after every event the agent handles and added to the send time of what it sends | 0                           |
| intra-callback ordering | `kernel.delay(extra)` adds to all later sends in the same callback                                              | 0                           |

**Assumptions.** Latency is symmetric unless `latency_fn` says otherwise;
there is no queueing at the exchange gateway beyond `_busy_until`; message
loss does not exist.

**Limitations.** No random jitter, no distance/venue table, no co-location
tier. A stochastic model is a one-line `latency_fn` away but nobody has
written one.

---

## 3. Exchange agent — `exchange.py::Exchange`

**Responsibilities.** Validate orders, match them, keep the book, answer
snapshot requests, write the tape and the LOBSTER orderbook file. It is
itself an agent (id 0 by convention) so every order and reply goes through
the kernel and incurs latency.

**Inputs.** `LimitOrderMsg`, `MarketOrderMsg`, `CancelOrderMsg`,
`BookSnapshotRequestMsg` (see `docs/exchange_rules.md`).

**Outputs.** `OrderAcceptedMsg`, `OrderRejectedMsg`, `FillMsg`, `DoneMsg`,
`BookSnapshotMsg`; `Exchange.tape: list[LobsterEvent]`; `Exchange.book_rec`
(one LOBSTER orderbook row per tape event, `docs/exchange_rules.md` §9a);
`get_snapshot(depth)` for out-of-band readers (the recorder could use it,
the replay does).

**Internal state.**

| field                           | type                    | purpose                                                                                                                                            |
| ------------------------------- | ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `bids`, `asks`                  | `dict[int, PriceLevel]` | price (ticks) → level; `PriceLevel.orders` is an insertion-ordered dict (FIFO), `PriceLevel.total_size` the cached depth                           |
| `_bid_heap`, `_ask_heap`        | `list[int]`             | best-price lookup; stale entries are dropped lazily in `_best_price`                                                                               |
| `orders_by_id`                  | `dict[int, LimitOrder]` | every resting order                                                                                                                                |
| `_order_seq`, `_trade_seq`      | counters                | exchange-assigned ids                                                                                                                              |
| `tape`                          | `list[LobsterEvent]`    | the output                                                                                                                                         |
| `book_rec`                      | `RowRecorder` or `None` | the LOBSTER orderbook file: one int64 row of `4 × book_levels` columns per tape event, kept in numpy chunks in memory or spilled to `.npy` files   |
| `book_levels`, `_book_template` | `int`, `ndarray`        | recorded depth per side (default 10; `None` or 0 turns recording off) and the all-empty row (sentinel prices, zero sizes) copied into each new row |

**Key assumptions.** One instrument. Prices and sizes are exact integers once
inside. Everything is good-till-cancel. No fees. Orderbook recording is on by
default (10 levels per side).

**Interfaces.** Kernel (`on_message`), tape readers, `get_snapshot`, and the
`book_rec` readers (`to_array`, `iter_chunks`, `to_csv`).

**Known limitations.** See `exchange_rules.md` §10: no amend, no
time-in-force, no reason codes, aggregated snapshots only, absolute
increment tolerance. Memory: the orderbook rows can be spilled to disk
(`exchange_rules.md` §9a), but the message tape is still a Python list of
`LobsterEvent`s, roughly 200 B per event, so a very long run is bounded by
the tape.

### 3a. Matching engine — `Exchange._match`

Price-time priority, maker-price fills, walks levels, decrement-and-cancel
STP. Pseudocode in `docs/pseudocode_and_flowcharts.md` §2. Verified by 76
conformance tests (`tests/test_exchange.py`, `tests/test_determinism.py`;
37 of them cover the orderbook recording)
and, against real data, by the Kraken replay in taker mode on a full
day (2026-08-04): 99.8 % of historical sweeps reproduced at the same prices,
100 % at the same quantity, 99.2 % of the maker orders Kraken filled are the
ones the engine fills (`docs/historical_validation.md`).

### 3b. Order book — `Exchange.bids / asks / heaps`

`O(1)` add, cancel and fill (dict + cached level total), `O(log n)` best-price
when a level empties, `O(L log k)` for a depth-`k` snapshot (`heapq.nlargest`
over the `L` price levels that hold size). Memory is one `LimitOrder` (slots)
per resting order. The replay holds a full Kraken SOL/USD window (≈ 600
orders, 100 levels per side) and processes a 3 M-event day in about 60 s with orderbook recording off.

Recording costs one such snapshot per tape event and 8 × 4 × `book_levels`
bytes per event (320 B at the default 10 levels). On a synthetic flow against
a book of about 200 levels the event rate fell from ≈ 34 k to ≈ 16 k events/s,
so the replay switches it off. With `book_spill_dir` set only one chunk
(65 536 rows ≈ 21 MB) stays in memory however long the run is.

---

## 4. Trading agents — `agent/`

All agents share the same shape: `kernel_start` schedules the first wake-up;
`on_wakeup` looks at the book (asks for a snapshot) and/or sends orders, then
schedules the next wake-up; `on_message` reacts to the exchange's replies.
Wake-up intervals are exponential (Poisson arrivals) with the agent's own
`numpy` generator, so adding an agent does not change another agent's draws.

| agent                  | file                              | behaviour                                                                                                                                                         | inputs                                                         | state                                                                      | limitations                                                                                                                                                 |
| ---------------------- | --------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------- | -------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `MarketMaker`          | `agent/market_maker.py`           | every wake-up: cancel both quotes, read depth-1 snapshot, re-quote `mid ± spread/2` with `post_only=True`                                                         | `spread, quote_size, tick_size, initial_mid, wake_up_freq`     | `bid_id, ask_id, client_to_exchange, pending_cancels, inventory, last_mid` | one level per side; no inventory control; on `santa-fe-bm-ref` it is replaced by the per-level Santa Fe quoter around an exogenous Brownian reference price |
| `InventoryMarketMaker` | `agent/inventory_market_maker.py` | quotes a ladder of `n_levels` on each side around `reservation = mid − skew × inventory`; stops quoting a side at `± max_inventory`                               | `spread, quote_size, skew, n_levels, level_gap, max_inventory` | `inventory, cash, live, client_to_exchange`                                | skew is linear; no volatility term (Avellaneda–Stoikov would add `γσ²(T−t)`)                                                                                |
| `ValueTrader`          | `agent/value_trader.py`           | observes an OU fundamental (`OUOracle`) with noise; market-buys if belief > best ask, market-sells if belief < best bid                                           | `OUOracle(mu, theta, sigma, r0)`, `obs_noise_std, order_size`  | oracle cache                                                               | fixed order size; always crosses the spread                                                                                                                 |
| `NoiseTrader`          | `agent/noise_trader.py`           | random-side market order of `U(0.5, 1.5) × order_size`                                                                                                            | `order_size, wake_up_freq`                                     | none                                                                       | never posts limit orders                                                                                                                                    |
| `ExecutionAgent`       | `agent/execution_agent.py`        | sells (or buys) `total_size` from `start_at`, all at once or as `n_slices` TWAP children `slice_interval` apart; records arrival mid and implementation shortfall | `total_size, start_at, side, n_slices, slice_interval`         | `filled, cash, arrival_mid, fills, unfilled_slices`                        | market orders only; no VWAP, no depth-sensitive sizing, no Almgren–Chriss (planned as a benchmark, see below)                                               |

All snapshot consumers multiply the integer ticks/lots by `tick_size` /
`lot_size` (commit on `chloe`, after the exchange changed its snapshot units).

**Liquidation agent — planned.** Almgren–Chriss as a *benchmark schedule*
(not a replacement for the book simulator): parameters `σ, λ (risk
aversion), T, η (temporary impact), γ (permanent impact)`; it produces a
trade list `n_1 … n_N` that the `ExecutionAgent` then sends as market or
marketable-limit slices. Compared against immediate, TWAP and VWAP
schedules on the same frozen background market.

---

## 5. Recorder / analytics layer — `recorder.py`, `chart_calm.py`, `sol_analysis/`, `tests/history_replay/`

| piece                                                                                    | responsibility                                                                                                                          | input                           | output                                                    |
| ---------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------- | --------------------------------------------------------- |
| `Recorder` (agent)                                                                       | every `freq` request a depth-1 snapshot; log best bid/ask, mid, spread, maker inventory & P&L, quantity sold                            | kernel messages                 | `rows` → CSV                                              |
| `Exchange.book_rec` (`RowRecorder`)                                                      | one LOBSTER orderbook row per tape event: top `book_levels` per side after the event                                                    | the exchange's own book changes | numpy array, `.npy` chunks, or header-less CSV (`to_csv`) |
| `chart_calm.py`                                                                          | plot three runs (baseline, dump, TWAP) as differences from baseline                                                                     | the CSVs                        | PNG                                                       |
| `main.py::tape_to_dataframe`                                                             | LOBSTER tape → DataFrame                                                                                                                | `Exchange.tape`                 | DataFrame / CSV                                           |
| `sol_analysis/replay_tape.py`, `analyze.py`, `pair_panels.py` (Desktop, not yet in repo) | replay a simulated tape into one-second samples; compare book shape, spread, depth, return ACF against Kai's Coinbase/Kraken statistics | tape CSV, Kai's targets         | PNGs, `table.md`                                          |
| `tests/history_replay/`                                                                  | historical replay through the exchange; conformance of the engine against real Kraken L3                                                | parquet day files               | `report.md`, `metrics.json`, PNGs                         |

**Limitations.** No single "analytics layer" API yet; three scripts with
different inputs. The sponsor's requirement that every reported number be
traceable to a tape record is met for the exchange tape (LOBSTER message tape
and the event-aligned orderbook file) but not yet for a liquidation tape or a
fixed-interval snapshot tape (see `event_tape_schema.md`).

---

## 6. Calibration engine — current state and design

**What exists.** Kai's measurement pipeline (outside this repo) produces,
per pair, the Extended Santa Fe parameters: limit-order arrival rate per
level `λ_l`, cancel rate per resting unit `ν_l`, market-order rate `μ`,
typical order size `q0`, daily volatility, and the empirical targets
(book shape, spread distribution, return and |return| ACF). On
`santa-fe-bm-ref`, `pairs/<pair>_rates.csv` + `<pair>_scalars.json` feed
`pairs/run_pair.py`, which builds the agents and runs one day; the
comparison scripts then score the run.

**Responsibilities (target design).**

1. *Direct estimation* — closed-form rates from the L3 data (what Kai does).
2. *Simulation-based refinement* — Simulated Method of Moments: choose the
   parameter vector θ that minimises a weighted loss over the stylised-fact
   statistics; Optuna as the optimiser; Bayesian calibration deferred.
3. *Freeze and hand off* — write `calibrated_params.json` with the data
   version and seed; the liquidation experiments load it read-only.

**Objective function (proposal, to be agreed with Kai and Zijie).**
`L(θ) = Σ_i w_i · ((s_i(θ) − ŝ_i) / tol_i)²` over statistics `s_i`, with the
P0/P1/P2 priority of the stylised-facts study setting the weights:

| priority | statistics                                                                        | weight | tolerance                              |
| -------- | --------------------------------------------------------------------------------- | ------ | -------------------------------------- |
| P0       | median depth ratio across 100 levels; P(spread = 1 tick); trade volume per second | 1.0    | 30 % relative                          |
| P1       | daily volatility of the mid; return ACF at lags 1, 5, 30 s                        | 0.5    | 30 % relative / ±0.05 absolute for ACF |
| P2       | \|return\| ACF at lags 1, 30 s; order-size distribution quantiles                 | 0.25   | ±0.05 absolute / 30 % relative         |

Estimation set vs. validation set: calibrate on the training period
(e.g. the first ten of Kai's fourteen July days), freeze, and report all
P0–P2 statistics on the remaining days without re-fitting. Known
liquidation events, if any are identified, stay out of calibration.

**Boundary.** The background market is calibrated with *no* liquidation
agent present. The liquidation agent is injected afterwards as a
counterfactual; its outcomes never feed back into θ. This is what prevents
circular calibration.

**Limitations today.** Step 2 and 3 are not implemented; parameters are
hand-copied from Kai's table into CSV/JSON. The reference price is an
exogenous Brownian motion whose σ is set from daily volatility; the
simulated mid realises only 40–60 % of it, which SMM would correct by
scaling σ or by making the maker re-anchor faster.

---

## 7. Reproducibility and auditability

| requirement                 | status                                                                                                            |
| --------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| fixed seed → identical tape | yes (`tests/test_determinism.py`; per-agent `numpy` generators)                                                   |
| saved configuration per run | partial: `run_pair.py` writes `<pair>_run.json` (parameters, seed, tape path); `run_demo.py` only prints          |
| data version                | not recorded; proposal: SHA-256 of the parquet files used for calibration, written into `calibrated_params.json`  |
| code version                | not recorded; proposal: `git rev-parse HEAD` into every run JSON                                                  |
| event tape                  | LOBSTER message tape and event-aligned orderbook file, yes; liquidation tape and fixed-interval snapshot tape, no |
| summary metrics             | `sol_analysis` tables, `reports/replay/<day>/report.md`                                                           |
