import datetime as dt
import itertools
import math
from typing import Optional

import numpy as np

from exchange import (
    BookView,
    CancelOrderMsg,
    DoneMsg,
    LimitOrderMsg,
    OrderAcceptedMsg,
    OrderRejectedMsg,
    Side,
)
from kernel import AgentId, Kernel, Oracle


class MarketMaker:
    def __init__(
        self,
        my_id: AgentId,
        exchange_id: AgentId,
        kernel: Kernel,
        book: BookView,
        rng: np.random.Generator,
        quote_rates: list[float],
        cancel_rates: list[float],
        quote_size: float,
        tick_size: float = 0.01,
        initial_mid: float = 100.0,
        oracle: Optional[Oracle] = None,
    ):
        self.my_id = my_id
        self.exchange_id = exchange_id
        self.kernel = kernel
        self.book = book
        self.rng = rng
        self.quote_rates = np.asarray(quote_rates, dtype=float)
        self.cancel_rates = np.asarray(cancel_rates, dtype=float)
        self.quote_size = quote_size
        self.tick_size = tick_size
        self.oracle = oracle
        self.m = round(initial_mid / tick_size)  # reference price, in ticks

        self.r_lo = 2 * self.quote_rates.sum()  # total limit order arrival rate
        self.cancel_rates_max = self.cancel_rates.max()
        self._bound = self.r_lo

        self._order_seq = itertools.count(1)
        self.pending: dict[int, tuple[Side, int]] = {}  # client id -> (side, ticks)
        self.resting: dict[int, tuple[Side, int]] = {}  # exchange id -> (side, ticks)

    def kernel_start(self, start_time: dt.datetime) -> None:
        if self.oracle is not None:
            self.oracle.initialize(start_time)
            self.m = round(self.oracle.get_price(start_time) / self.tick_size)
        self._schedule(start_time, self.r_lo)

    def kernel_stop(self, stop_time: dt.datetime) -> None:
        pass

    def on_wakeup(self, current_time: dt.datetime) -> None:
        if self.oracle is not None:
            self.m = round(self.oracle.get_price(current_time) / self.tick_size)
        else:
            bid, ask = self.book.best_bid_ticks(), self.book.best_ask_ticks()
            if bid is not None and ask is not None:
                self.m = (bid + ask) / 2  # keep the last mid if a side is empty

        n_levels = len(self.quote_rates)
        volume = [self._volume(level) for level in range(1, n_levels + 1)]
        cum = np.cumsum(
            np.concatenate([2 * self.quote_rates, self.cancel_rates * volume])
        )
        rate = cum[-1]  # true total intensity r_lo + sum(nu_l * V_l)
        if self.rng.random() < min(1.0, rate / self._bound):  # otherwise thinned
            u = self.rng.uniform(0, rate)
            k = int(np.searchsorted(cum, u, side="right"))
            if k < n_levels:
                self._submit(k + 1)
            else:
                self._cancel(k - n_levels + 1)
        self._schedule(current_time, rate)

    def on_message(self, current_time: dt.datetime, msg) -> None:
        if isinstance(msg, OrderAcceptedMsg):
            self.resting[msg.order_id] = self.pending.pop(msg.client_order_id)
        elif isinstance(msg, OrderRejectedMsg):
            self.pending.pop(msg.client_order_id, None)
        elif isinstance(msg, DoneMsg):
            self.resting.pop(msg.order_id, None)

    def _schedule(self, now: dt.datetime, rate: float) -> None:
        self._bound = rate + self.cancel_rates_max * self.quote_size * len(self.pending)
        wait = float(self.rng.exponential(1 / self._bound))
        self.kernel.set_wakeup(self.my_id, now + dt.timedelta(seconds=wait))

    def _submit(self, level: int) -> None:
        side = Side.BUY if self.rng.random() < 0.5 else Side.SELL
        ticks = self._ticks(side, level)
        client_id = self.my_id * 1_000_000 + next(self._order_seq)
        self.pending[client_id] = (side, ticks)
        order = LimitOrderMsg(
            self.my_id,
            client_id,
            side,
            self._usd(ticks),
            self.quote_size,
            post_only=True,
        )
        self.kernel.send_message(self.my_id, self.exchange_id, order)

    def _cancel(self, level: int) -> None:
        ids = [
            oid
            for oid, (side, ticks) in self.resting.items()
            if ticks == self._ticks(side, level)
        ]
        if not ids:
            return
        order_id = ids[self.rng.integers(len(ids))]
        del self.resting[order_id]
        self.kernel.send_message(
            self.my_id, self.exchange_id, CancelOrderMsg(self.my_id, order_id)
        )

    def _volume(self, level: int) -> float:
        return sum(
            self.book.size_at(side, self._usd(self._ticks(side, level)))
            for side in (Side.BUY, Side.SELL)
        )

    def _ticks(self, side: Side, level: int) -> int:
        if side is Side.BUY:
            return math.ceil(self.m) - level
        return math.floor(self.m) + level

    def _usd(self, ticks: int) -> float:
        return round(ticks * self.tick_size, 8)
