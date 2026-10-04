# Output event-tape schema

## 1. What exists: the LOBSTER message tape

`Exchange.tape` is a list of `LobsterEvent`; `main.py::tape_to_dataframe`
writes it as a CSV with the LOBSTER column order.

| column | type | content |
|---|---|---|
| Time | datetime | simulated time of the book change |
| Event Type | int | 1 submission, 2 partial cancel (STP), 3 deletion, 4 visible execution |
| Order ID | int | exchange order id of the **resting** order |
| Size | int | lots affected |
| Price | int | price × 10 000 (so ticks × tick_size × 10 000) |
| Direction | int | +1 the resting order is a bid, −1 an ask |

It records every book change and is enough to rebuild the book, which is
what `sol_analysis/replay_tape.py` does. It does not record rejections,
market orders that found no liquidity, the taker's identity, the agent
behind an order, or client ids.

## 1a. What exists: the LOBSTER orderbook file

`Exchange.book_rec` is the matching LOBSTER *orderbook* file. After every line
appended to the message tape the exchange appends one row holding the top
`book_levels` (default 10) price levels per side *after* that event. Row `i`
belongs to tape line `i`; the file has no time column, time comes from the
tape.

| column (level `i = 1 … N`) | type | content |
|---|---|---|
| `AskPrice_i` | int | price × 10 000 of the i-th best ask; 9 999 999 999 if the level is empty |
| `AskSize_i` | int | lots resting at that price, all orders aggregated; 0 if empty |
| `BidPrice_i` | int | price × 10 000 of the i-th best bid; −9 999 999 999 if empty |
| `BidSize_i` | int | lots resting at that price; 0 if empty |

Columns come in groups of four per level in the order above
(`AskPrice_1, AskSize_1, BidPrice_1, BidSize_1, AskPrice_2, …`), `4 × N`
columns in total. Prices use the same fixed point as the tape's `Price`
column; sizes are in lots like the tape's `Size` column (original LOBSTER
uses shares). Validation rules, memory behaviour and the constructor
arguments are in `exchange_rules.md` §9a.

```python
book = pd.DataFrame(exchange.book_rec.to_array(), index=tape["Time"])  # tape = tape_to_dataframe(...)
exchange.book_rec.to_csv("orderbook_10.csv")                           # header-less, streamed
```

Like the message tape it records book changes only: a rejected order, or a
market order that finds nothing to hit, produces neither a tape line nor a
row, and the empty book before the first event has no row.

## 2. Proposed authoritative event tape

One row per exchange decision. Field names follow the sponsor's list; the
"today" column says where the value already exists.

| field | type | today | note |
|---|---|---|---|
| `seq` | int | kernel `Event.seq` (not exposed) | global sequence number, ties broken deterministically |
| `sim_time` | datetime µs | `LobsterEvent.time` | exchange processing time |
| `send_time` | datetime µs | — | when the agent sent the message (`Kernel.send_message` knows it) |
| `recv_time` | datetime µs | = `sim_time` | exchange receive time; equals processing time unless a gateway queue is modelled |
| `agent_id` | int | `LimitOrderMsg.agent_id` | owner of the order |
| `order_id` | int | yes | exchange-assigned |
| `client_order_id` | int | in the message | agent-assigned |
| `instrument` | str | — | one exchange per instrument today; constant per tape |
| `side` | `BUY`/`SELL` | yes | of **this** order (not of the resting side) |
| `order_type` | `LIMIT`/`MARKET`/`MODIFY`/`CANCEL` | partly | |
| `price` | float | yes (ticks × tick) | limit price; empty for market |
| `orig_qty` | float | in the message | |
| `remaining_qty` | float | derivable | after this event |
| `time_in_force` | `GTC`/`IOC`/`FOK`/`GTD` | implicit | GTC for limits, IOC for markets today |
| `event` | `ADD`/`MODIFY`/`CANCEL`/`REJECT`/`EXPIRE`/`FILL` | 1/2/3/4 | REJECT and EXPIRE are new |
| `status` | `NEW`/`PARTIALLY_FILLED`/`FILLED`/`CANCELED`/`REJECTED`/`EXPIRED` | derivable | |
| `trade_id` | int | yes on fills | one id per trade, shared by maker and taker rows |
| `liquidity` | `MAKER`/`TAKER` | `FillMsg.liquidity` | |
| `reason` | str / code | `OrderRejectedMsg.reason`, `DoneMsg.reason` | |
| `parent_liquidation_id` | int | — | links a child slice to the liquidation experiment |
| `child_order_id` | int | — | the execution agent's slice number |

Two rows per fill (maker and taker) rather than one, so that every agent's
activity can be filtered by `agent_id` alone.

## 3. Three related outputs

| tape | granularity | produced by | status |
|---|---|---|---|
| exchange event tape (above) | every decision | `Exchange` | LOBSTER subset exists |
| liquidation execution tape | every child order and fill of the liquidation agent, with `parent_liquidation_id`, arrival mid, benchmark prices | `ExecutionAgent` | fields exist in memory (`fills`, `arrival_mid`); not written |
| order-book snapshot tape, event-aligned | top-N levels after every tape event (LOBSTER orderbook file: `AskPrice_1, AskSize_1, BidPrice_1, BidSize_1, …`) | `Exchange.book_rec` | exists (§1a); N = `book_levels`, default 10 |
| order-book snapshot tape, fixed interval | top-N levels every Δt | a `Recorder` with `depth=N`, or the last row at or before each sample time of the event-aligned file | depth-1 CSV exists; the `Recorder` does not write N > 1 |

Every number in a report should be computable from these three files plus
the run configuration (`parameters, seed, data version, code version`), which
is the sponsor's auditability requirement.
