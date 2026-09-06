import datetime as dt

import numpy as np
import pandas as pd

from agent.market_maker import MarketMaker
from agent.noise_trader import NoiseTrader
from agent.value_trader import OUOracle, ValueTrader
from exchange import Exchange, LobsterEvent
from kernel import AgentId, Kernel

start_time = dt.datetime(2026, 1, 1, 9, 30)
duration: dt.timedelta = dt.timedelta(hours=1)
n_noise_traders = 5
seed = 42

# 0: exchange, 1: market_maker, 2: value_trader, 3...: noise traders
kernel = Kernel(3 + n_noise_traders, default_latency=dt.timedelta(milliseconds=1))

exchange = Exchange(AgentId(0), kernel, tick_size=0.01, lot_size=0.0001)

market_maker = MarketMaker(
    AgentId(1),
    exchange_id=AgentId(0),
    kernel=kernel,
    wake_up_freq=dt.timedelta(seconds=1),
    spread=0.10,
    quote_size=1.0,
    tick_size=0.01,
    initial_mid=100.0,
    rng=np.random.default_rng(seed),
)

oracle = OUOracle(
    start_time=start_time,
    mu=100.0,
    theta=0.05,
    sigma=0.5,
    r0=100.0,
    rng=np.random.default_rng(seed + 1),
)

value_trader = ValueTrader(
    AgentId(2),
    exchange_id=AgentId(0),
    kernel=kernel,
    oracle=oracle,
    wake_up_freq=dt.timedelta(seconds=3),
    obs_noise_std=0.3,
    order_size=1.0,
    rng=np.random.default_rng(seed + 2),
)

noise_traders = [
    NoiseTrader(
        AgentId(3 + i),
        exchange_id=AgentId(0),
        kernel=kernel,
        wake_up_freq=dt.timedelta(seconds=2),
        order_size=0.5,
        rng=np.random.default_rng(seed + 100 + i),
    )
    for i in range(n_noise_traders)
]

agents = [exchange, market_maker, value_trader, *noise_traders]
kernel.set_agents(agents)
kernel.run(start_time, start_time + duration)


def tape_to_dataframe(tape: list[LobsterEvent]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Time": [e.time for e in tape],
            "Event Type": [e.event_type.value for e in tape],
            "Order ID": [e.order_id for e in tape],
            "Size": [e.size for e in tape],
            "Price": [e.price for e in tape],
            "Direction": [e.direction for e in tape],
        }
    )


tape = tape_to_dataframe(exchange.tape)
if not tape.empty:
    print(tape.describe(include="all"))
