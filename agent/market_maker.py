import datetime as dt
import itertools
from typing import Optional

import numpy as np

from exchange import (
    BookSnapshotMsg,
    BookSnapshotRequestMsg,
    CancelOrderMsg,
    FillMsg,
    LimitOrderMsg,
    Side,
)
from kernel import AgentId, Kernel


class MarketMaker:
    def __init__(
        self,
        my_id: AgentId,
        exchange_id: AgentId,
        kernel: Kernel,
        rng: np.random.Generator,
        wake_up_freq: dt.timedelta = dt.timedelta(seconds=1),
        spread: float = 0.10,
        quote_size: float = 1.0,
        tick_size: float = 0.01,
        initial_mid: float = 100.0,
    ):
        self.my_id = my_id
        self.exchange_id = exchange_id
        self.kernel = kernel
        self.wake_up_freq = wake_up_freq
        self.spread = spread
        self.quote_size = quote_size
        self.tick_size = tick_size
        self.last_mid = initial_mid
        self.rng = rng

        self.inventory = 0.0
        self.bid_id: Optional[int] = None
        self.ask_id: Optional[int] = None
        self._order_seq = itertools.count(1)

    def kernel_start(self, start_time: dt.datetime) -> None:
        self.kernel.set_wakeup(self.my_id, start_time)

    def kernel_stop(self, stop_time: dt.datetime) -> None:
        pass

    def on_wakeup(self, current_time: dt.datetime) -> None:
        self._cancel_quotes()
        self.kernel.send_message(
            self.my_id, self.exchange_id, BookSnapshotRequestMsg(self.my_id, depth=1)
        )
        interval = dt.timedelta(
            seconds=float(self.rng.exponential(self.wake_up_freq.total_seconds()))
        )
        self.kernel.set_wakeup(self.my_id, current_time + interval)

    def on_message(self, current_time: dt.datetime, msg) -> None:
        if isinstance(msg, BookSnapshotMsg):
            self._requote(msg)
        elif isinstance(msg, FillMsg):
            self.inventory += msg.size if msg.side is Side.BUY else -msg.size
        # OrderAcceptedMsg / DoneMsg / OrderRejectedMsg：ignore

    def _requote(self, snapshot: BookSnapshotMsg) -> None:
        if snapshot.bids and snapshot.asks:
            mid = (snapshot.bids[0][0] + snapshot.asks[0][0]) / 2
        elif snapshot.bids:
            mid = snapshot.bids[0][0]
        elif snapshot.asks:
            mid = snapshot.asks[0][0]
        else:
            mid = self.last_mid
        self.last_mid = mid

        half_spread = self.spread / 2
        bid_price = self._round_to_tick(mid - half_spread)
        ask_price = self._round_to_tick(mid + half_spread)

        self.bid_id = self.my_id * 1_000_000 + next(self._order_seq)
        self.ask_id = self.my_id * 1_000_000 + next(self._order_seq)
        self.kernel.send_message(
            self.my_id,
            self.exchange_id,
            LimitOrderMsg(
                self.my_id,
                self.bid_id,
                Side.BUY,
                bid_price,
                self.quote_size,
                post_only=True,
            ),
        )
        self.kernel.send_message(
            self.my_id,
            self.exchange_id,
            LimitOrderMsg(
                self.my_id,
                self.ask_id,
                Side.SELL,
                ask_price,
                self.quote_size,
                post_only=True,
            ),
        )

    def _cancel_quotes(self) -> None:
        if self.bid_id is not None:
            self.kernel.send_message(
                self.my_id, self.exchange_id, CancelOrderMsg(self.my_id, self.bid_id)
            )
            self.bid_id = None
        if self.ask_id is not None:
            self.kernel.send_message(
                self.my_id, self.exchange_id, CancelOrderMsg(self.my_id, self.ask_id)
            )
            self.ask_id = None

    def _round_to_tick(self, price: float) -> float:
        return round(round(price / self.tick_size) * self.tick_size, 10)
