import datetime as dt
import itertools

import numpy as np

from exchange import MarketOrderMsg, Side
from kernel import AgentId, Kernel


class NoiseTrader:
    def __init__(
        self,
        my_id: AgentId,
        exchange_id: AgentId,
        kernel: Kernel,
        rng: np.random.Generator,
        wake_up_freq: dt.timedelta = dt.timedelta(seconds=1),
        order_size: float = 1.0,
    ):
        self.my_id = my_id
        self.exchange_id = exchange_id
        self.kernel = kernel
        self.wake_up_freq = wake_up_freq
        self.order_size = order_size
        self.rng = rng
        self._order_seq = itertools.count(1)

    def kernel_start(self, start_time: dt.datetime) -> None:
        self.kernel.set_wakeup(self.my_id, start_time)

    def kernel_stop(self, stop_time: dt.datetime) -> None:
        pass

    def on_wakeup(self, current_time: dt.datetime) -> None:
        side = Side.BUY if self.rng.random() < 0.5 else Side.SELL
        size = round(float(self.rng.uniform(0.5, 1.5)) * self.order_size, 6)
        order_id = self.my_id * 1_000_000 + next(self._order_seq)
        self.kernel.send_message(
            self.my_id,
            self.exchange_id,
            MarketOrderMsg(self.my_id, order_id, side, size),
        )
        self._schedule_next_wakeup(current_time)

    def on_message(self, current_time: dt.datetime, msg) -> None:
        pass

    def _schedule_next_wakeup(self, now: dt.datetime) -> None:
        interval = dt.timedelta(
            seconds=float(self.rng.exponential(self.wake_up_freq.total_seconds()))
        )
        self.kernel.set_wakeup(self.my_id, now + interval)
