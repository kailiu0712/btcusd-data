# Exchange validation rules and acceptance / rejection criteria

Source of truth: `exchange.py` (class `Exchange`), commit `997e246` and later.
Everything below is what the code does today. Items the sponsor asked for that
are **not implemented** are listed at the end, so nobody has to guess.

## 1. Instrument and grid

| parameter | where set | default | rule |
|---|---|---|---|
| `tick_size` | `Exchange(tick_size=…)` | 0.01 | must be a multiple of 1e-4 (LOBSTER prints price × 10 000 as an integer); otherwise `ValueError` at construction |
| `lot_size` | `Exchange(lot_size=…)` | 1e-8 | any positive float |
| price precision | derived | | a price is valid if `round(price / tick_size) * tick_size` is within `tick_size × 1e-6` of the submitted price |
| quantity precision | derived | | a size is valid if `round(size / lot_size) * lot_size` is within `lot_size × 1e-6` of the submitted size |

Internally every price is an integer number of ticks and every size an
integer number of lots (`LimitOrder.price: int`, `LimitOrder.size: int`).
Fills are converted back with `_ticks_to_price` / `_lots_to_size`.

One instrument per `Exchange` instance. There is no instrument field in the
messages; a multi-asset simulation uses one `Exchange` agent per pair.

**Precision pitfall (found by the Kraken replay).** The increment check is an
absolute tolerance of `lot_size × 1e-6`. With `lot_size = 1e-8` that is 1e-14,
smaller than the floating-point error of `lots × 1e-8` for sizes above a few
thousand units (24 445.203166 SOL fails). A caller must build the float as
`round(size / lot_size) * lot_size` — exactly what the exchange will rebuild —
or the order is rejected as "invalid size increment". The replay does this in
`ExchangeMirror._qty_ok`. A relative tolerance, or integer lots on the wire,
would remove the trap.

## 2. Supported order types and messages

Agent → exchange (`kernel.send_message(agent, exchange_id, msg)`):

| message | fields | meaning |
|---|---|---|
| `LimitOrderMsg` | `agent_id, client_order_id, side, price, size, post_only=False` | good-till-cancel limit order |
| `MarketOrderMsg` | `agent_id, client_order_id, side, size` | immediate-or-cancel market order |
| `CancelOrderMsg` | `agent_id, order_id` | cancel by **exchange** order id |
| `BookSnapshotRequestMsg` | `agent_id, depth=10` | ask for the top `depth` levels |

Exchange → agent:

| message | fields | when |
|---|---|---|
| `OrderAcceptedMsg` | `client_order_id, order_id` | order passed validation; carries the exchange-assigned id |
| `OrderRejectedMsg` | `client_order_id, reason` | validation failed; for a cancel, `client_order_id` holds the order id that was not found |
| `FillMsg` | `order_id, trade_id, price, size, side, liquidity` | one per fill, to both sides; `liquidity` is `"maker"` or `"taker"` |
| `DoneMsg` | `order_id, reason` | order left the book: `"filled"`, `"canceled"`, `"no_liquidity"`, `"self-trade"` |
| `BookSnapshotMsg` | `bids, asks` as `[(price_ticks, total_lots)]` | reply to a snapshot request. **Integers in ticks and lots** since commit `7d93b85`; every consumer must multiply by `tick_size` / `lot_size` |

Order ids are assigned by the exchange (`itertools.count(1)`), trade ids
likewise. The agent's `client_order_id` is only echoed in the accept/reject.

## 3. Validation sequence for a limit order (`_handle_limit`)

```
1. price on tick grid?  size on lot grid?   no -> REJECT "invalid price/size increment"
2. post_only and would cross?                yes -> REJECT "post_only order would cross the book"
3. assign order_id, send OrderAcceptedMsg
4. match against the opposite side (section 5)
5. remainder > 0 -> rest in the book, log SUBMISSION to the tape
   remainder = 0 -> DoneMsg("filled")
```

"Would cross" means `price >= best ask` for a buy or `price <= best bid` for a
sell. A limit that is marketable and not post-only executes as far as its
limit allows and rests the remainder at its limit price (standard marketable
limit behaviour, verified by `tests/test_exchange.py::TestMarketableLimits`).

## 4. Validation sequence for a market order (`_handle_market`)

```
1. size on lot grid?            no -> REJECT "invalid size increment"
2. assign order_id, OrderAcceptedMsg
3. match until filled or the opposite side is empty
4. DoneMsg("filled") or DoneMsg("no_liquidity")   -- never rests
```

A market order on an empty book is accepted and immediately done with
`no_liquidity`; it does not rest (`TestEmptyBookAndSnapshots`).

## 5. Matching rules (`_match`)

* **Price priority**: best opposite price first (bid heap / ask heap, lazily
  cleaned).
* **Time priority** within a price: the level's `orders` dict keeps insertion
  order; the oldest order is `next(iter(orders.values()))`. A partially filled
  resting order keeps its position (`test_partially_filled_order_keeps_queue_position`).
* **Fill price** = the resting order's price (maker price).
* **Walks levels**: an incoming order consumes level after level until filled
  or (for a limit) the next level is beyond its limit.
* **Self-trade prevention**: if the resting order belongs to the same
  `agent_id` as the incoming order, the overlap is *decremented from both*
  without a trade (decrement-and-cancel). If the resting order goes to zero it
  is removed with `DoneMsg("self-trade")` and a DELETION on the tape; otherwise
  a PARTIAL_CANCEL is logged. Matching then continues with the next resting
  order. There is no option for cancel-newest or cancel-both.

## 6. Cancellation (`_handle_cancel`)

```
order_id unknown, already filled, or owned by another agent -> REJECT "order not found"
otherwise remove, log DELETION of the remaining size, DoneMsg("canceled")
```

Cancels are by exchange order id. An agent that wants to cancel before the
accept has arrived must remember the client id and send the cancel when the
`OrderAcceptedMsg` comes back (`MarketMaker.pending_cancels` does this).

## 7. Rejection reasons

Reasons are free-text strings, not codes. The complete list in the code:

| reason string | raised by | cause |
|---|---|---|
| `"invalid price/size increment"` | `_handle_limit` | price not on tick grid, size not on lot grid, or either ≤ 0 / None |
| `"invalid size increment"` | `_handle_market` | size not on lot grid or ≤ 0 |
| `"post_only order would cross the book"` | `_handle_limit` | post-only limit at or through the opposite best |
| `"order not found"` | `_handle_cancel` | unknown id, already gone, or another agent's order |

Silent coercion does not happen anywhere: an off-grid price is rejected, not
rounded (`TestGridAndValidation`).

## 8. Determinism

The exchange has no randomness. Given the same sequence of messages at the
same simulated times it produces the same ids, fills and tape
(`tests/test_determinism.py` runs the whole simulation twice with a fixed
seed and compares the tapes).

## 9. Tape

Every book change is appended to `Exchange.tape` as a `LobsterEvent`
(`time, event_type, order_id, size, price, direction`). Event types:
1 SUBMISSION, 2 PARTIAL_CANCEL (only from self-trade prevention), 3 DELETION,
4 EXECUTION_VISIBLE. `price` is `ticks × tick_size × 10 000` (LOBSTER
convention), `direction` is the **resting** side (+1 bid, −1 ask). See
`docs/event_tape_schema.md` for the proposed richer tape. With recording on
(the default), each tape line is followed by one orderbook row, see §9a.

## 9a. Orderbook snapshot recording

Next to every tape line the exchange appends one row of the LOBSTER
*orderbook* file: the top `book_levels` price levels per side **after** that
event. Row `i` belongs to tape line `i`. The file has no time column; time
comes from the tape (`docs/event_tape_schema.md` §1a).

| constructor argument | default | meaning |
|---|---|---|
| `book_levels` | 10 | levels per side recorded; `None` or 0 turns recording off (`book_rec is None`) |
| `book_spill_dir` | `None` | `None`: full chunks stay in memory; a path: each full chunk is written there as `orderbook_NNNNNN.npy` and only one chunk stays resident |
| `book_chunk_rows` | 65 536 | rows per chunk |

* **Row layout**: `4 × book_levels` int64 columns in LOBSTER order,
  `AskPrice_1, AskSize_1, BidPrice_1, BidSize_1, AskPrice_2, …`; best level
  first on each side.
* **Units**: price = ticks × tick_size × 10 000, the same fixed point as the
  tape's `Price`; size = lots, the same unit as the tape's `Size` (original
  LOBSTER uses shares).
* **Empty level**: ask price 9 999 999 999, bid price −9 999 999 999, size 0.
* **Levels** are aggregated over orders. A level with zero total size never
  appears: execution and STP lines are logged before the emptied level is
  deleted from the book, so the snapshot skips such levels (otherwise they
  would take one of the `book_levels` slots).
* **When a row is written**: exactly when a tape line is. Rejected orders and
  market orders that find no liquidity write neither; the empty book before
  the first event has no row.
* **Reading**: `book_rec.to_array()` (loads everything), `iter_chunks()`
  (chunk by chunk, spilled chunks are memory-mapped), `to_csv(path)`
  (header-less LOBSTER CSV, streamed). `kernel_stop` writes the last partial
  chunk to disk when `book_spill_dir` is set.
* **Cost**: 8 × 4 × `book_levels` bytes per row (320 B at 10 levels, so 1 M
  events ≈ 320 MB in memory; with `book_spill_dir` the resident part stays at
  one chunk, ≈ 21 MB at the default) and one `O(L log k)` snapshot per tape
  event, see `components.md` §3b for the throughput effect.

## 10. Not implemented (sponsor checklist vs. code)

| requested | status | note |
|---|---|---|
| order amendment (modify price / size) | **missing** | the only way is cancel + new order, which loses queue priority. The Kraken replay has to emulate `modify` this way (`tests/history_replay/replay.py::ExchangeMirror.modify`). Kraken keeps priority on a size *decrease*; a `ModifyOrderMsg` that keeps priority when size decreases and re-queues when size increases or price changes would match Coinbase/Kraken behaviour |
| time-in-force (GTC / IOC / FOK / GTD) | **missing** | limit orders are implicitly GTC, market orders implicitly IOC. No FOK, no expiry, no `expire` event |
| rejection reason codes | **missing** | strings only (section 7) |
| instrument field | **missing** | one `Exchange` per instrument |
| STP mode choice | partial | decrement-and-cancel only |
| book snapshot with per-order detail | **missing** | snapshots are level-aggregated |
| maker/taker fee | **missing** | `FillMsg.liquidity` identifies the side; no fee is charged |
| price bands / max order size / circuit breaker | **missing** | any on-grid price is accepted |
