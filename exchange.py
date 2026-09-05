import datetime as dt
import heapq
import itertools
from collections import deque
from dataclasses import dataclass
from enum import Enum, auto
from typing import Optional, Union

from kernel import AgentId, Kernel


class Side(Enum):
    BUY = auto()
    SELL = auto()


# agent -> exchange


@dataclass
class LimitOrderMsg:
    agent_id: AgentId
    order_id: int
    side: Side
    price: float
    size: float
    post_only: bool = False


@dataclass
class MarketOrderMsg:
    agent_id: AgentId
    order_id: int
    side: Side
    size: float


@dataclass
class CancelOrderMsg:
    agent_id: AgentId
    order_id: int


@dataclass
class BookSnapshotRequestMsg:
    agent_id: AgentId
    depth: int = 10


# exchange -> agent


@dataclass
class OrderAcceptedMsg:
    order_id: int


@dataclass
class OrderRejectedMsg:
    order_id: int
    reason: str


@dataclass
class FillMsg:
    order_id: int
    trade_id: int
    price: float
    size: float
    side: Side
    liquidity: str  # "maker" | "taker"


@dataclass
class DoneMsg:
    order_id: int
    reason: str  # "filled" | "canceled" | "no_liquidity" | "self-trade"


@dataclass
class BookSnapshotMsg:
    bids: list[tuple[float, float]]  # (price, total volume)
    asks: list[tuple[float, float]]


@dataclass
class MarketOrder:
    order_id: int
    agent_id: AgentId
    side: Side
    size: float
    time: dt.datetime


@dataclass
class LimitOrder:
    order_id: int
    agent_id: AgentId
    side: Side
    price: float
    size: float
    time: dt.datetime


class Exchange:
    """a single-pair FIFO exchange"""

    def __init__(
        self,
        my_id: AgentId,
        kernel: Kernel,
        tick_size: float = 0.01,
        lot_size: float = 1e-8,
    ):
        self.my_id = my_id
        self.kernel = kernel
        self.tick_size = tick_size
        self.lot_size = lot_size

        self.bids: dict[float, deque[LimitOrder]] = {}
        self.asks: dict[float, deque[LimitOrder]] = {}
        self._bid_heap: list[float] = []
        self._ask_heap: list[float] = []
        self.orders_by_id: dict[int, LimitOrder] = {}
        self._trade_seq = itertools.count(1)
        self.trade_tape: list[tuple[dt.datetime, float, float]] = []

    # protocol

    def kernel_start(self, start_time: dt.datetime) -> None:
        pass

    def kernel_stop(self, stop_time: dt.datetime) -> None:
        pass

    def on_wakeup(self, current_time: dt.datetime) -> None:
        pass

    def on_message(self, current_time: dt.datetime, msg) -> None:
        if isinstance(msg, LimitOrderMsg):
            self._handle_limit(current_time, msg)
        elif isinstance(msg, MarketOrderMsg):
            self._handle_market(current_time, msg)
        elif isinstance(msg, CancelOrderMsg):
            self._handle_cancel(current_time, msg)
        elif isinstance(msg, BookSnapshotRequestMsg):
            self._handle_snapshot_request(current_time, msg)

    # order handling

    def _handle_limit(self, now: dt.datetime, msg: LimitOrderMsg) -> None:
        if not self._valid_price(msg.price) or not self._valid_size(msg.size):
            self._route(
                msg.agent_id,
                OrderRejectedMsg(msg.order_id, "invalid price/size increment"),
            )
            return
        if msg.post_only and self._would_cross(msg.side, msg.price):
            self._route(
                msg.agent_id,
                OrderRejectedMsg(msg.order_id, "post_only order would cross the book"),
            )
            return

        order = LimitOrder(
            msg.order_id, msg.agent_id, msg.side, msg.price, msg.size, now
        )
        self._route(order.agent_id, OrderAcceptedMsg(order.order_id))
        self._match(now, order)

        if order.size > 0:
            self._add_resting_order(order)
        else:
            self._route(order.agent_id, DoneMsg(order.order_id, "filled"))

    def _handle_market(self, now: dt.datetime, msg: MarketOrderMsg) -> None:
        if not self._valid_size(msg.size):
            self._route(
                msg.agent_id, OrderRejectedMsg(msg.order_id, "invalid size increment")
            )
            return

        order = MarketOrder(msg.order_id, msg.agent_id, msg.side, msg.size, now)
        self._route(order.agent_id, OrderAcceptedMsg(order.order_id))
        self._match(now, order)

        reason = "filled" if order.size <= 0 else "no_liquidity"
        self._route(order.agent_id, DoneMsg(order.order_id, reason))

    def _handle_cancel(self, now: dt.datetime, msg: CancelOrderMsg) -> None:
        order = self.orders_by_id.get(msg.order_id)
        if order is None or order.agent_id != msg.agent_id:
            self._route(msg.agent_id, OrderRejectedMsg(msg.order_id, "order not found"))
            return
        book = self.bids if order.side is Side.BUY else self.asks
        book[order.price].remove(order)
        if not book[order.price]:
            del book[order.price]
        del self.orders_by_id[order.order_id]
        self._route(msg.agent_id, DoneMsg(order.order_id, "canceled"))

    def _handle_snapshot_request(
        self, now: dt.datetime, msg: BookSnapshotRequestMsg
    ) -> None:
        bids = self._levels(Side.BUY, msg.depth)
        asks = self._levels(Side.SELL, msg.depth)
        self._route(msg.agent_id, BookSnapshotMsg(bids, asks))

    # matching mechanism

    def _match(
        self, now: dt.datetime, incoming: Union[LimitOrder, MarketOrder]
    ) -> None:
        opposite_side = Side.SELL if incoming.side is Side.BUY else Side.BUY
        book = self.asks if opposite_side is Side.SELL else self.bids

        while incoming.size > 0:
            best_price = self._best_price(opposite_side)
            if best_price is None:
                break
            if isinstance(incoming, LimitOrder):
                crosses = (
                    incoming.side is Side.BUY and best_price <= incoming.price
                ) or (incoming.side is Side.SELL and best_price >= incoming.price)
                if not crosses:
                    break

            queue = book[best_price]
            while queue and incoming.size > 0:
                resting = queue[0]

                if resting.agent_id == incoming.agent_id:
                    # STP (decrement-and-cancel)
                    dec = min(resting.size, incoming.size)
                    resting.size -= dec
                    incoming.size -= dec
                    if resting.size <= 0:
                        queue.popleft()
                        del self.orders_by_id[resting.order_id]
                        self._route(
                            resting.agent_id, DoneMsg(resting.order_id, "self-trade")
                        )
                    continue

                trade_size = min(resting.size, incoming.size)
                trade_id = next(self._trade_seq)
                resting.size -= trade_size
                incoming.size -= trade_size
                self.trade_tape.append((now, best_price, trade_size))
                self._route(
                    resting.agent_id,
                    FillMsg(
                        resting.order_id,
                        trade_id,
                        best_price,
                        trade_size,
                        resting.side,
                        "maker",
                    ),
                )
                self._route(
                    incoming.agent_id,
                    FillMsg(
                        incoming.order_id,
                        trade_id,
                        best_price,
                        trade_size,
                        incoming.side,
                        "taker",
                    ),
                )
                if resting.size <= 0:
                    queue.popleft()
                    del self.orders_by_id[resting.order_id]
                    self._route(resting.agent_id, DoneMsg(resting.order_id, "filled"))

            if not queue:
                del book[best_price]

    # order maintainence

    def _add_resting_order(self, order: LimitOrder) -> None:
        book = self.bids if order.side is Side.BUY else self.asks
        if order.price not in book:
            book[order.price] = deque()
            self._push_price(order.side, order.price)
        book[order.price].append(order)
        self.orders_by_id[order.order_id] = order

    def _push_price(self, side: Side, price: float) -> None:
        heap = self._bid_heap if side is Side.BUY else self._ask_heap
        heapq.heappush(heap, -price if side is Side.BUY else price)

    def _best_price(self, side: Side) -> Optional[float]:
        heap = self._bid_heap if side is Side.BUY else self._ask_heap
        book = self.bids if side is Side.BUY else self.asks
        while heap:
            price = -heap[0] if side is Side.BUY else heap[0]
            if book.get(price):
                return price
            heapq.heappop(heap)
        return None

    def _would_cross(self, side: Side, price: float) -> bool:
        opposite_best = self._best_price(Side.SELL if side is Side.BUY else Side.BUY)
        if opposite_best is None:
            return False
        return price >= opposite_best if side is Side.BUY else price <= opposite_best

    def _levels(self, side: Side, depth: int) -> list[tuple[float, float]]:
        book = self.bids if side is Side.BUY else self.asks
        prices = sorted(book, reverse=(side is Side.BUY))[:depth]
        return [(p, sum(o.size for o in book[p])) for p in prices]

    # validation

    def _valid_price(self, price: Optional[float]) -> bool:
        if price is None or price <= 0:
            return False
        steps = price / self.tick_size
        return abs(steps - round(steps)) < 1e-9

    def _valid_size(self, size: Optional[float]) -> bool:
        if size is None or size <= 0:
            return False
        steps = size / self.lot_size
        return abs(steps - round(steps)) < 1e-6

    # internal

    def _route(self, agent_id: AgentId, msg) -> None:
        self.kernel.send_message(self.my_id, agent_id, msg)
