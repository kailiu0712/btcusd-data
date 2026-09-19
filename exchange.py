import datetime as dt
import heapq
import itertools
from dataclasses import dataclass
from enum import Enum, auto
from typing import Optional, Union

from kernel import AgentId, Kernel


class Side(Enum):
    BUY = auto()
    SELL = auto()


# agent -> exchange


@dataclass(slots=True)
class LimitOrderMsg:
    agent_id: AgentId
    client_order_id: int
    side: Side
    price: float
    size: float
    post_only: bool = False


@dataclass(slots=True)
class MarketOrderMsg:
    agent_id: AgentId
    client_order_id: int
    side: Side
    size: float


@dataclass(slots=True)
class CancelOrderMsg:
    agent_id: AgentId
    order_id: int


@dataclass(slots=True)
class BookSnapshotRequestMsg:
    agent_id: AgentId
    depth: int = 10


# exchange -> agent


@dataclass(slots=True)
class OrderAcceptedMsg:
    client_order_id: int
    order_id: int


@dataclass(slots=True)
class OrderRejectedMsg:
    client_order_id: int
    reason: str


@dataclass(slots=True)
class FillMsg:
    order_id: int
    trade_id: int
    price: float
    size: float
    side: Side
    liquidity: str  # "maker" | "taker"


@dataclass(slots=True)
class DoneMsg:
    order_id: int
    reason: str  # "filled" | "canceled" | "no_liquidity" | "self-trade"


@dataclass(slots=True)
class BookSnapshotMsg:
    bids: list[tuple[float, float]]  # (price, total volume)
    asks: list[tuple[float, float]]


# internal order representation


@dataclass(slots=True)
class MarketOrder:
    order_id: int
    agent_id: AgentId
    side: Side
    size: int
    time: dt.datetime


@dataclass(slots=True)
class LimitOrder:
    order_id: int
    agent_id: AgentId
    side: Side
    price: int
    size: int
    time: dt.datetime


class PriceLevel:
    __slots__ = ("total_size", "orders")

    def __init__(self) -> None:
        self.total_size: int = 0
        self.orders: dict[int, LimitOrder] = {}


# LOBSTER tape


class LobsterEventType(Enum):
    SUBMISSION = 1
    PARTIAL_CANCEL = 2
    DELETION = 3
    EXECUTION_VISIBLE = 4


@dataclass(slots=True)
class LobsterEvent:
    time: dt.datetime
    event_type: LobsterEventType
    order_id: int
    size: int  # lot
    price: int  # price * 10000
    direction: int  # 1 = buy, -1 = sell (maker side)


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

        price_scale = tick_size * 10_000
        if abs(price_scale - round(price_scale)) > 1e-6:
            raise ValueError(
                "tick_size must be a multiple of 1e-4 to be representable in LOBSTER's "
                "price*10000 fixed-point convention"
            )
        self._price_scale = round(price_scale)

        self.bids: dict[int, PriceLevel] = {}
        self.asks: dict[int, PriceLevel] = {}
        self._bid_heap: list[int] = []
        self._ask_heap: list[int] = []
        self.orders_by_id: dict[int, LimitOrder] = {}
        self._trade_seq = itertools.count(1)
        self._order_seq = itertools.count(1)
        self.tape: list[LobsterEvent] = []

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
        price = self._price_to_ticks(msg.price)
        size = self._size_to_lots(msg.size)
        if price is None or size is None:
            self._route(
                msg.agent_id,
                OrderRejectedMsg(msg.client_order_id, "invalid price/size increment"),
            )
            return
        if msg.post_only and self._would_cross(msg.side, price):
            self._route(
                msg.agent_id,
                OrderRejectedMsg(
                    msg.client_order_id, "post_only order would cross the book"
                ),
            )
            return

        order_id = next(self._order_seq)
        order = LimitOrder(order_id, msg.agent_id, msg.side, price, size, now)
        self._route(
            order.agent_id, OrderAcceptedMsg(msg.client_order_id, order.order_id)
        )
        self._match(now, order)

        if order.size > 0:
            self._add_resting_order(order)
            self._log(
                now,
                LobsterEventType.SUBMISSION,
                order.order_id,
                order.size,
                order.price,
                self._direction(order.side),
            )
        else:
            self._route(order.agent_id, DoneMsg(order.order_id, "filled"))

    def _handle_market(self, now: dt.datetime, msg: MarketOrderMsg) -> None:
        size = self._size_to_lots(msg.size)
        if size is None:
            self._route(
                msg.agent_id,
                OrderRejectedMsg(msg.client_order_id, "invalid size increment"),
            )
            return

        order_id = next(self._order_seq)
        order = MarketOrder(order_id, msg.agent_id, msg.side, size, now)
        self._route(
            order.agent_id, OrderAcceptedMsg(msg.client_order_id, order.order_id)
        )
        self._match(now, order)

        reason = "filled" if order.size <= 0 else "no_liquidity"
        self._route(order.agent_id, DoneMsg(order.order_id, reason))

    def _handle_cancel(self, now: dt.datetime, msg: CancelOrderMsg) -> None:
        order = self.orders_by_id.get(msg.order_id)
        if order is None or order.agent_id != msg.agent_id:
            self._route(msg.agent_id, OrderRejectedMsg(msg.order_id, "order not found"))
            return

        book = self.bids if order.side is Side.BUY else self.asks
        level = book[order.price]
        del level.orders[order.order_id]
        level.total_size -= order.size
        if not level.orders:
            del book[order.price]

        del self.orders_by_id[order.order_id]
        self._log(
            now,
            LobsterEventType.DELETION,
            order.order_id,
            order.size,
            order.price,
            self._direction(order.side),
        )
        self._route(msg.agent_id, DoneMsg(order.order_id, "canceled"))

    def _handle_snapshot_request(
        self, now: dt.datetime, msg: BookSnapshotRequestMsg
    ) -> None:
        bids = self._levels(Side.BUY, msg.depth)
        asks = self._levels(Side.SELL, msg.depth)
        self._route(msg.agent_id, BookSnapshotMsg(bids, asks))

    def get_snapshot(self, depth: int = 10) -> BookSnapshotMsg:
        bids = self._levels(Side.BUY, depth)
        asks = self._levels(Side.SELL, depth)
        return BookSnapshotMsg(bids, asks)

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

            level = book[best_price]
            orders = level.orders
            while orders and incoming.size > 0:
                resting = next(iter(orders.values()))

                if resting.agent_id == incoming.agent_id:
                    # STP (decrement-and-cancel)
                    dec = min(resting.size, incoming.size)
                    resting.size -= dec
                    incoming.size -= dec
                    level.total_size -= dec
                    direction = self._direction(resting.side)
                    if resting.size <= 0:
                        del orders[resting.order_id]
                        del self.orders_by_id[resting.order_id]
                        self._log(
                            now,
                            LobsterEventType.DELETION,
                            resting.order_id,
                            dec,
                            resting.price,
                            direction,
                        )
                        self._route(
                            resting.agent_id, DoneMsg(resting.order_id, "self-trade")
                        )
                    else:
                        self._log(
                            now,
                            LobsterEventType.PARTIAL_CANCEL,
                            resting.order_id,
                            dec,
                            resting.price,
                            direction,
                        )
                    continue

                trade_size = min(resting.size, incoming.size)
                trade_id = next(self._trade_seq)
                resting.size -= trade_size
                incoming.size -= trade_size
                level.total_size -= trade_size
                self._log(
                    now,
                    LobsterEventType.EXECUTION_VISIBLE,
                    resting.order_id,
                    trade_size,
                    best_price,
                    self._direction(resting.side),
                )
                fill_price = self._ticks_to_price(best_price)
                fill_size = self._lots_to_size(trade_size)
                self._route(
                    resting.agent_id,
                    FillMsg(
                        resting.order_id,
                        trade_id,
                        fill_price,
                        fill_size,
                        resting.side,
                        "maker",
                    ),
                )
                self._route(
                    incoming.agent_id,
                    FillMsg(
                        incoming.order_id,
                        trade_id,
                        fill_price,
                        fill_size,
                        incoming.side,
                        "taker",
                    ),
                )
                if resting.size <= 0:
                    del orders[resting.order_id]
                    del self.orders_by_id[resting.order_id]
                    self._route(resting.agent_id, DoneMsg(resting.order_id, "filled"))

            if not orders:
                del book[best_price]

    # order maintainence

    def _add_resting_order(self, order: LimitOrder) -> None:
        book = self.bids if order.side is Side.BUY else self.asks
        level = book.get(order.price)
        if level is None:
            level = PriceLevel()
            book[order.price] = level
            self._push_price(order.side, order.price)
        level.orders[order.order_id] = order
        level.total_size += order.size
        self.orders_by_id[order.order_id] = order

    def _push_price(self, side: Side, price: int) -> None:
        heap = self._bid_heap if side is Side.BUY else self._ask_heap
        heapq.heappush(heap, -price if side is Side.BUY else price)

    def _best_price(self, side: Side) -> Optional[int]:
        heap = self._bid_heap if side is Side.BUY else self._ask_heap
        book = self.bids if side is Side.BUY else self.asks
        while heap:
            price = -heap[0] if side is Side.BUY else heap[0]
            if price in book:
                return price
            heapq.heappop(heap)
        return None

    def _would_cross(self, side: Side, price: int) -> bool:
        opposite_best = self._best_price(Side.SELL if side is Side.BUY else Side.BUY)
        if opposite_best is None:
            return False
        return price >= opposite_best if side is Side.BUY else price <= opposite_best

    def _levels(self, side: Side, depth: int) -> list[tuple[float, float]]:
        book = self.bids if side is Side.BUY else self.asks
        if not book:
            return []
        if side is Side.BUY:
            prices = heapq.nlargest(depth, book.keys())
        else:
            prices = heapq.nsmallest(depth, book.keys())
        return [
            (self._ticks_to_price(p), self._lots_to_size(book[p].total_size))
            for p in prices
        ]

    # tick/lot <-> float

    def _price_to_ticks(self, price: Optional[float]) -> Optional[int]:
        if price is None or price <= 0:
            return None
        ticks = round(price / self.tick_size)
        if abs(ticks * self.tick_size - price) > self.tick_size * 1e-6:
            return None
        return ticks

    def _ticks_to_price(self, ticks: int) -> float:
        return round(ticks * self.tick_size, 8)

    def _size_to_lots(self, size: Optional[float]) -> Optional[int]:
        if size is None or size <= 0:
            return None
        lots = round(size / self.lot_size)
        if abs(lots * self.lot_size - size) > self.lot_size * 1e-6:
            return None
        return lots

    def _lots_to_size(self, lots: int) -> float:
        return lots * self.lot_size

    def _direction(self, side: Side) -> int:
        return 1 if side is Side.BUY else -1

    # internal

    def _log(
        self,
        time: dt.datetime,
        event_type: LobsterEventType,
        order_id: int,
        size: int,
        price_ticks: int,
        direction: int,
    ) -> None:
        self.tape.append(
            LobsterEvent(
                time,
                event_type,
                order_id,
                size,
                price_ticks * self._price_scale,
                direction,
            )
        )

    def _route(self, agent_id: AgentId, msg) -> None:
        self.kernel.send_message(self.my_id, agent_id, msg)
