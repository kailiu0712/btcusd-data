# Pseudocode of the important loops, flow charts, and event time

Pseudocode follows the code line by line but drops bookkeeping. Flow charts
are Mermaid (GitHub renders them). Where a chart and the code could
disagree, the code wins; file and function names are given so the reader
can check.

## 1. Kernel main loop — `kernel.py::Kernel.run`

```
run(start_time, stop_time):
    now = start_time
    busy_until[a] = start_time   for every agent a
    for every agent a: a.kernel_start(start_time)      # agents schedule their first wake-up

    while queue not empty and queue.min.time <= stop_time:
        event = pop_min(queue)                         # ordered by (time, seq)
        now = event.time                               # <-- the virtual clock jumps here
        a = event.agent_id

        if busy_until[a] > now:                        # agent still processing the previous event
            push(queue, Event(busy_until[a], a, event.type, event.payload))
            continue

        extra_delay = 0
        if event.type == WAKEUP:  agents[a].on_wakeup(now)
        else:                     agents[a].on_message(now, event.payload)

        busy_until[a] = now + compute_delay[a] + extra_delay

    for every agent a: a.kernel_stop(stop_time)


send_message(sender, recipient, msg, delay=0):          # called by agents inside a callback
    send_time  = now + compute_delay[sender] + extra_delay + delay
    deliver_at = send_time + latency_fn(sender, recipient)
    push(queue, Event(deliver_at, recipient, MESSAGE, msg))

set_wakeup(agent, at_time):
    push(queue, Event(at_time, agent, WAKEUP))
```

```mermaid
flowchart TD
    A[start: now = start_time<br/>kernel_start on every agent] --> B{queue empty or<br/>next.time > stop_time?}
    B -- yes --> Z[kernel_stop on every agent]
    B -- no --> C[pop earliest event<br/>now = event.time]
    C --> D{agent busy until<br/>later than now?}
    D -- yes --> E[re-queue event at busy_until] --> B
    D -- no --> F{WAKEUP or MESSAGE?}
    F -- WAKEUP --> G[agent.on_wakeup now]
    F -- MESSAGE --> H[agent.on_message now, payload]
    G --> I[busy_until = now + compute_delay + extra_delay]
    H --> I
    I --> B
```

### Event time, in one paragraph

The simulator has no clock that ticks. `now` is simply the timestamp of the
event being processed, and the queue is sorted by timestamp, so time only
moves forward and only to instants where something is scheduled. A message
sent at `now` is *not* processed at `now`: it is placed in the queue at
`now + latency`, and the recipient sees it when the loop reaches that
instant. Two events with the same timestamp are processed in the order they
were queued (`seq`), which is what makes a run reproducible. A simulated
hour with 30 k events takes however long 30 k Python callbacks take, not an
hour. The replay in `tests/history_replay/` uses the same idea with the real exchange
timestamps from Kraken as the event times.

## 2. Matching loop — `exchange.py::Exchange._match`

Every `tape …` line below (and in sections 3 and 4) is a call to `_log`, which
also records one orderbook row (section 2a).

```
_match(now, incoming):                     # incoming: LimitOrder or MarketOrder, size in lots
    book = asks if incoming.side == BUY else bids

    while incoming.size > 0:
        best = best_price(opposite side)                       # heap top, stale entries skipped
        if best is None: break                                 # nothing to hit
        if incoming is a LimitOrder and best does not satisfy incoming.price: break

        level = book[best]
        while level.orders not empty and incoming.size > 0:
            resting = first order in level.orders               # FIFO: insertion order

            if resting.agent_id == incoming.agent_id:          # self-trade prevention
                dec = min(resting.size, incoming.size)
                resting.size -= dec;  incoming.size -= dec;  level.total_size -= dec
                if resting.size == 0: remove resting, tape DELETION, DoneMsg(resting, "self-trade")
                else:                 tape PARTIAL_CANCEL
                continue

            qty = min(resting.size, incoming.size)             # the trade
            trade_id = next trade id
            resting.size -= qty;  incoming.size -= qty;  level.total_size -= qty
            tape EXECUTION_VISIBLE(resting.order_id, qty, best, resting side)
            FillMsg -> resting.agent  (price = best, liquidity = "maker")
            FillMsg -> incoming.agent (price = best, liquidity = "taker")
            if resting.size == 0: remove resting, DoneMsg(resting, "filled")

        if level.orders empty: delete book[best]                # heap entry cleaned lazily later
```

```mermaid
flowchart TD
    S[incoming order] --> A{size > 0?}
    A -- no --> END[done]
    A -- yes --> B{opposite side<br/>has a price?}
    B -- no --> END
    B -- yes --> C{limit order and<br/>best beyond limit?}
    C -- yes --> END
    C -- no --> D[take oldest order at best price]
    D --> E{same agent?}
    E -- yes --> F[decrement both,<br/>no trade  STP] --> G{level empty?}
    E -- no --> H[trade qty = min sizes<br/>at resting price<br/>Fill to both, tape EXECUTION] --> G
    G -- yes --> I[remove price level] --> A
    G -- no --> A
```

## 2a. Recording an orderbook row — `Exchange._log`, `Exchange._record_book`

```
_log(time, type, order_id, size, price_ticks, direction):
    tape.append(LobsterEvent(time, type, order_id, size, price_ticks * price_scale, direction))
    _record_book()

_record_book():
    if book_rec is None: return                              # book_levels = None or 0
    row = book_rec.new_row()                                 # view into the current chunk
    row[:] = template                                        # ask price 9999999999, bid price -9999999999, sizes 0
    for i, (p, s) in enumerate(levels(SELL, N)): row[4i]   = p * price_scale; row[4i+1] = s
    for i, (p, s) in enumerate(levels(BUY,  N)): row[4i+2] = p * price_scale; row[4i+3] = s

levels(side, N):                                             # best first, (price_ticks, lots)
    live = prices p in book[side] with book[side][p].total_size > 0
    return the N best of live

new_row():                                                   # RowRecorder
    if the chunk is full: keep it in memory, or write it to <spill_dir>/orderbook_NNNNNN.npy
                          and reuse the buffer; start at row 0
    return the next row of the chunk
```

The `total_size > 0` filter matters. In `_match` the EXECUTION and STP lines
are logged *before* the emptied level is removed (`del book[best]` at the end
of the level loop), so at that moment the level still exists with
`total_size == 0`. Without the filter the row would show a level of size 0 and
push a real level out of the top N.

## 3. Limit order entry — `Exchange._handle_limit`

```
_handle_limit(now, msg):
    price = to_ticks(msg.price);  size = to_lots(msg.size)
    if price is None or size is None:            reject "invalid price/size increment"; return
    if msg.post_only and would_cross(side, price): reject "post_only order would cross the book"; return
    order = LimitOrder(next order id, agent, side, price, size, now)
    OrderAcceptedMsg -> agent
    _match(now, order)
    if order.size > 0: add to book (new PriceLevel if needed, push price on heap); tape SUBMISSION
    else:              DoneMsg(order, "filled")
```

```mermaid
flowchart TD
    A[LimitOrderMsg] --> B{price on tick grid<br/>and size on lot grid?}
    B -- no --> R1[OrderRejectedMsg<br/>invalid increment]
    B -- yes --> C{post_only and<br/>would cross?}
    C -- yes --> R2[OrderRejectedMsg<br/>would cross]
    C -- no --> D[assign order_id<br/>OrderAcceptedMsg]
    D --> E[_match]
    E --> F{remainder > 0?}
    F -- yes --> G[rest in book<br/>tape SUBMISSION]
    F -- no --> H[DoneMsg filled]
```

Market orders are the same without the price checks and never rest:
after `_match`, `DoneMsg("filled")` or `DoneMsg("no_liquidity")`.

## 4. Cancel — `Exchange._handle_cancel`

```
_handle_cancel(now, msg):
    order = orders_by_id.get(msg.order_id)
    if order is None or order.agent_id != msg.agent_id: reject "order not found"; return
    remove order from its level; level.total_size -= order.size; delete level if empty
    tape DELETION(order.order_id, order.size, order.price)
    DoneMsg(order, "canceled")
```

## 5. A market maker's cycle — `agent/market_maker.py`

```
on_wakeup(now):
    cancel both quotes (by exchange id if the accept has arrived, otherwise remember as pending)
    send BookSnapshotRequestMsg(depth=1)
    next wake-up at now + Exponential(wake_up_freq)

on_message(now, msg):
    BookSnapshotMsg:   mid = (best bid + best ask)/2 * tick_size      # ticks -> USD
                       send post-only bid at mid - spread/2 and ask at mid + spread/2
    OrderAcceptedMsg:  remember client -> exchange id; if a cancel was pending, send it now
    FillMsg:           inventory += size (buy) or -= size (sell)
    DoneMsg:           forget the id
```

The Santa Fe maker on `santa-fe-bm-ref` replaces the single quote with a
ladder of 100 levels per side, each level's arrival rate `λ_l` and cancel
rate `ν_l × resting units` driving Poisson wake-ups, centred on an
exogenous Brownian reference price `m(t) = m(0) + σ W(t)`,
`σ = daily_vol × price / √86400`.

```mermaid
sequenceDiagram
    participant K as Kernel
    participant M as MarketMaker
    participant X as Exchange
    K->>M: on_wakeup(t)
    M->>X: CancelOrderMsg ×2   (t + latency)
    M->>X: BookSnapshotRequestMsg
    X-->>M: DoneMsg canceled ×2
    X-->>M: BookSnapshotMsg (ticks, lots)
    M->>X: LimitOrderMsg bid, post_only
    M->>X: LimitOrderMsg ask, post_only
    X-->>M: OrderAcceptedMsg ×2
    Note over M: next wake-up at t + Exp(1/freq)
```

## 6. Execution agent (TWAP) — `agent/execution_agent.py`

```
kernel_start:  wake-up at start_at
on_wakeup(now):
    if slices_sent == n_slices: return
    send BookSnapshotRequestMsg(depth=1)             # read the screen before trading
on_message:
    BookSnapshotMsg:  if first: arrival_mid = mid     # the benchmark price
                      send MarketOrderMsg(side, total_size / n_slices); slices_sent += 1
                      if slices_sent < n_slices: wake-up at now + slice_interval
    FillMsg:          filled += size; cash += price*size (sell) or -= (buy); keep (t, price, size)
    DoneMsg no_liquidity: unfilled_slices += 1       # the book ran out: reported, not hidden
result: implementation shortfall (bps) = (avg fill - arrival_mid) / arrival_mid * 1e4 * sign
```

## 7. Historical replay loop — `tests/history_replay/replay.py::run_replay`

```
load_day(file):   sort rows by exchange_timestamp (stable), and inside one timestamp
                  apply trade (0) < modify/delete (1) < add (2) < snapshot (3)

run_replay(table, mode):
    ref = RefBook();  mir = ExchangeMirror()                   # reference book and the real Exchange
    if mode == "taker": groups, exec_at, skip = group_trades(table)   # sweeps <-> maker events

    for each row i in order:
        if row is a SNAPSHOT block:
            if we already have a book:
                compare mir and ref against the snapshot  (checkpoint 'snapshot', gap_s = silence before it)
            rebuild ref and mir from the snapshot, oldest order first      # re-sync
            continue

        now = exchange_timestamp[i]
        if mode == "taker" and i in exec_at:                   # execution point of a sweep
            fills, makers = mir.market(taker side, total qty)
            record price set, qty, VWAP, maker ids vs Kraken's trades

        if row is a TRADE:
            mirror mode: record whether trade price == mir.best(opposite); flag stale if the
                         book channel has been silent > 2 s
            continue

        if a 1-second sample is due: compare mir against ref  (checkpoint 'sample')

        ADD:    ref.add(...);     mir.add(...)       # LimitOrderMsg post_only=True (count rejections)
        MODIFY: ref.modify(...);  mir.modify(...)    # cancel + resubmit, unless skipped (taker mode)
        DELETE: ref.delete(...);  mir.delete(...)    # CancelOrderMsg, unless skipped
```

```mermaid
flowchart TD
    A[next row] --> B{snapshot block?}
    B -- yes --> C[compare both books<br/>with the snapshot] --> D[rebuild both books<br/>from the snapshot] --> A
    B -- no --> E{taker mode and<br/>sweep starts here?}
    E -- yes --> F[MarketOrderMsg to Exchange<br/>compare fills with Kraken trades] --> G
    E -- no --> G{trade row?}
    G -- yes --> H[mirror: trade price vs<br/>Exchange best quote] --> A
    G -- no --> I{1 s sample due?}
    I -- yes --> J[compare Exchange<br/>with reference book] --> K
    I -- no --> K[apply add / modify / delete<br/>to reference and to Exchange]
    K --> A
```
