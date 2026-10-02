import datetime as dt
import itertools
import math

import numpy as np

from exchange import BookSnapshotMsg, BookSnapshotRequestMsg, MarketOrderMsg, Side
from kernel import AgentId, Kernel


class OUOracle:
    def __init__(
        self,
        start_time: dt.datetime,
        mu: float,
        theta: float,
        sigma: float,
        r0: float,
        rng: np.random.Generator,
    ):
        if theta <= 0:
            raise ValueError("OU process requires theta > 0 (mean-reversion speed)")
        self.mu = mu
        self.theta = theta
        self.sigma = sigma
        self.rng = rng

        self._last_time = start_time
        self._last_value = r0
        self._cache: dict[dt.datetime, float] = {start_time: r0}

    def value_at(self, t: dt.datetime) -> float:
        if t in self._cache:
            return self._cache[t]

        dt_sec = (t - self._last_time).total_seconds()
        if dt_sec < 0:
            raise ValueError(
                "OUOracle.value_at called with a time earlier than the last query"
            )

        decay = math.exp(-self.theta * dt_sec)
        mean = self.mu + (self._last_value - self.mu) * decay
        var = (self.sigma**2 / (2 * self.theta)) * (1 - decay**2)
        value = self.rng.normal(mean, math.sqrt(var)) if var > 0 else mean

        self._last_time = t
        self._last_value = value
        self._cache[t] = value
        return value


class ValueTrader:
    def __init__(
        self,
        my_id: AgentId,
        exchange_id: AgentId,
        oracle: OUOracle,
        kernel: Kernel,
        rng: np.random.Generator,
        wake_up_freq: dt.timedelta = dt.timedelta(seconds=2),
        obs_noise_std: float = 0.3,
        order_size: float = 1.0,
        tick_size: float = 0.01,
    ):
        self.tick_size = tick_size
        self.my_id = my_id
        self.exchange_id = exchange_id
        self.oracle = oracle
        self.kernel = kernel
        self.wake_up_freq = wake_up_freq
        self.obs_noise_std = obs_noise_std
        self.order_size = order_size
        self.rng = rng
        self._order_seq = itertools.count(1)

    def kernel_start(self, start_time: dt.datetime) -> None:
        self.kernel.set_wakeup(self.my_id, start_time)

    def kernel_stop(self, stop_time: dt.datetime) -> None:
        pass

    def on_wakeup(self, current_time: dt.datetime) -> None:
        self.kernel.send_message(
            self.my_id, self.exchange_id, BookSnapshotRequestMsg(self.my_id, depth=1)
        )
        interval = dt.timedelta(
            seconds=float(self.rng.exponential(self.wake_up_freq.total_seconds()))
        )
        self.kernel.set_wakeup(self.my_id, current_time + interval)

    def on_message(self, current_time: dt.datetime, msg) -> None:
        if not isinstance(msg, BookSnapshotMsg):
            return

        fundamental = self.oracle.value_at(current_time)
        belief = fundamental + float(self.rng.normal(0, self.obs_noise_std))

        # snapshot prices are in ticks (exchange >= 7d93b85); convert to USD
        best_ask = msg.asks[0][0] * self.tick_size if msg.asks else None
        best_bid = msg.bids[0][0] * self.tick_size if msg.bids else None
        order_id = self.my_id * 1_000_000 + next(self._order_seq)

        if best_ask is not None and belief > best_ask:
            self.kernel.send_message(
                self.my_id,
                self.exchange_id,
                MarketOrderMsg(self.my_id, order_id, Side.BUY, self.order_size),
            )
        elif best_bid is not None and belief < best_bid:
            self.kernel.send_message(
                self.my_id,
                self.exchange_id,
                MarketOrderMsg(self.my_id, order_id, Side.SELL, self.order_size),
            )
