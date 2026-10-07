import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd

from agent.liquidation import LiquidationBot
from agent.market_maker import MarketMaker
from agent.noise_trader import NoiseTrader
from exchange import Exchange, Side
from kernel import Kernel

seed = 42
rng = np.random.default_rng(seed)

start_time = dt.datetime(2026, 8, 24, 1, 15, 0)
sim_duration = dt.timedelta(hours=2)
stop_time = start_time + sim_duration

# from Kai's Coinbase SOL/USD analysis
tick_size = 0.01
lot_size = 0.01
order_size = 26.06
depth_ticks = 100
df = pd.read_csv("sol_usd_rates.csv")
quote_rates = df["quote_rates"].tolist()
cancel_rates = df["cancel_rates"].tolist()
trade_rate = 0.412219
init_price = 100.0
volatility = 0.04320 * init_price / math.sqrt(86400)

# LOBSTER recording
book_levels = 10
spill_dir = Path("output")

EXCHANGE_ID = 0
MARKET_MAKER_ID = 1
NOISE_TRADER_ID = 2
LIQUIDATION_BOT_ID = 3
n_agents = 4

kernel = Kernel(n_agents=n_agents)
exchange = Exchange(
    my_id=EXCHANGE_ID,
    kernel=kernel,
    tick_size=tick_size,
    lot_size=lot_size,
    book_levels=book_levels,
    spill_dir=spill_dir,
    msg_filename="sol_usd_message.csv",
    orderbook_filename="sol_usd_orderbook.csv",
)
book = exchange.book_view()

market_maker = MarketMaker(
    my_id=MARKET_MAKER_ID,
    exchange_id=EXCHANGE_ID,
    kernel=kernel,
    book=book,
    rng=rng,
    quote_rates=quote_rates,
    cancel_rates=cancel_rates,
    quote_size=order_size,
    tick_size=tick_size,
)

noise_trader = NoiseTrader(
    my_id=NOISE_TRADER_ID,
    exchange_id=EXCHANGE_ID,
    kernel=kernel,
    rng=rng,
    trade_rate=trade_rate,
    trade_size=order_size,
)

liq_start = start_time + dt.timedelta(minutes=30)
liq_end = start_time + dt.timedelta(minutes=90)
liquidation_bot = LiquidationBot(
    my_id=LIQUIDATION_BOT_ID,
    exchange_id=EXCHANGE_ID,
    kernel=kernel,
    side=Side.SELL,
    total_quantity=order_size * 10,
    start_time=liq_start,
    end_time=liq_end,
    num_slices=20,
    spill_dir=spill_dir,
    report_filename="liquidation_report.csv",
)

kernel.set_agents([exchange, market_maker, noise_trader, liquidation_bot])
print("Executing discrete-event simulation...")
kernel.run(start_time, stop_time, progress_bar=True)
print("Simulation complete. All CSV tapes and execution reports flushed.")
