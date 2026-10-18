import datetime as dt
import itertools
from dataclasses import dataclass, field
from typing import Any

from exchange import (
    BookView,
    DoneMsg,
    FillMsg,
    MarketOrderMsg,
    OrderAcceptedMsg,
    OrderRejectedMsg,
    Side,
)
from kernel import AgentId, Kernel


@dataclass
class Metaorder:
    """One TWAP metaorder: ``n_children`` market orders, equally spaced over
    ``duration_s`` (the first at ``start``, the last at
    ``start + (n-1) * duration_s / n``); quantities in schedule lots of
    ``TWAPScheduleBot.unit_size``."""

    meta_id: int
    side: Side
    start: dt.datetime
    duration_s: float
    lots: int
    n_children: int
    tags: dict = field(default_factory=dict)

    def child_lots(self) -> list[int]:
        base, extra = divmod(self.lots, self.n_children)
        return [base + (1 if k < extra else 0) for k in range(self.n_children)]

    def child_times(self) -> list[dt.datetime]:
        step = self.duration_s / self.n_children
        return [self.start + dt.timedelta(seconds=k * step) for k in range(self.n_children)]


class TWAPScheduleBot:
    """Executes a schedule of TWAP metaorders with market orders.

    Before each child it reads the best quotes from the exchange's read-only
    book view (the state the child will meet), and it keeps every fill, so each
    metaorder's execution can be measured afterwards.  It holds no inventory
    logic: the schedule is fixed in advance.

    A schedule lot is ``unit_size`` base units (here one q0 order), which may
    span many exchange lots.
    """

    def __init__(
        self,
        my_id: AgentId,
        exchange_id: AgentId,
        kernel: Kernel,
        book: BookView,
        metaorders: list[Metaorder],
        unit_size: float,
    ) -> None:
        self.my_id = my_id
        self.exchange_id = exchange_id
        self.kernel = kernel
        self.book = book
        self.metaorders = metaorders
        self.unit_size = unit_size
        self._queue = sorted(
            (t, m.meta_id, k, lots)
            for m in metaorders
            for k, (t, lots) in enumerate(zip(m.child_times(), m.child_lots()))
            if lots > 0
        )
        self._next = 0
        self._order_seq = itertools.count(1)
        self._cid_child: dict[int, tuple[int, int]] = {}
        self._oid_child: dict[int, tuple[int, int]] = {}
        self._side = {m.meta_id: m.side for m in metaorders}
        self.children: list[dict[str, Any]] = []
        self.fills: list[dict[str, Any]] = []
        self.unfilled: list[dict[str, Any]] = []

    # protocol

    def kernel_start(self, start_time: dt.datetime) -> None:
        if self._queue:
            self.kernel.set_wakeup(self.my_id, max(start_time, self._queue[0][0]))

    def kernel_stop(self, stop_time: dt.datetime) -> None:
        pass

    def on_wakeup(self, current_time: dt.datetime) -> None:
        while self._next < len(self._queue) and self._queue[self._next][0] <= current_time:
            t, meta_id, k, lots = self._queue[self._next]
            self._next += 1
            bid = self.book.best_bid_ticks()
            ask = self.book.best_ask_ticks()
            cid = next(self._order_seq)
            self._cid_child[cid] = (meta_id, k)
            self.children.append(
                {"meta_id": meta_id, "child": k, "time": current_time, "lots": lots,
                 "pre_bid_tick": bid, "pre_ask_tick": ask}
            )
            self.kernel.send_message(
                self.my_id,
                self.exchange_id,
                MarketOrderMsg(
                    agent_id=self.my_id,
                    client_order_id=cid,
                    side=self._side[meta_id],
                    size=round(lots * self.unit_size, 8),
                ),
            )
        if self._next < len(self._queue):
            self.kernel.set_wakeup(self.my_id, self._queue[self._next][0])

    def on_message(self, current_time: dt.datetime, msg: Any) -> None:
        if isinstance(msg, OrderAcceptedMsg):
            if msg.client_order_id in self._cid_child:
                self._oid_child[msg.order_id] = self._cid_child[msg.client_order_id]
        elif isinstance(msg, FillMsg):
            meta_id, k = self._oid_child.get(msg.order_id, (-1, -1))
            self.fills.append(
                {"meta_id": meta_id, "child": k, "time": current_time,
                 "price": msg.price, "size": msg.size}
            )
        elif isinstance(msg, DoneMsg):
            if msg.reason == "no_liquidity":
                meta_id, k = self._oid_child.get(msg.order_id, (-1, -1))
                self.unfilled.append({"meta_id": meta_id, "child": k, "time": current_time})
        elif isinstance(msg, OrderRejectedMsg):
            meta_id, k = self._cid_child.get(msg.client_order_id, (-1, -1))
            self.unfilled.append({"meta_id": meta_id, "child": k, "time": current_time,
                                  "reason": msg.reason})
