import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from agent.liquidation import LiquidationBot
from agent.noise_trader import NoiseTrader
from agent.smart_mm import SmartMM
from agent.smart_taker import SmartTaker
from exchange import Exchange, Side
from kernel import Kernel
from oracle.historical import HistoricalOracle

seed = 42
rng = np.random.default_rng(seed)

start_time = dt.datetime(2026, 8, 24, 1, 15, 0)
sim_duration = dt.timedelta(hours=2)
stop_time = start_time + sim_duration

# from Kai's Coinbase SOL/USD analysis
tick_size = 0.01
lot_size = 0.01
order_size = 26.06
trade_rate = 0.412219

# historical mid: one row per mid change; t = seconds since sim start
REF_CSV, REF_T_COL, REF_PX_COL = "sol_usd_ref_mid.csv", "time", "mid_price"
ref_df = pd.read_csv(REF_CSV)
oracle = HistoricalOracle(ref_df[REF_T_COL].to_numpy(), ref_df[REF_PX_COL].to_numpy())
oracle.initialize(start_time)

# LOBSTER recording
book_levels = 10
spill_dir = Path("output")

EXCHANGE_ID = 0
MARKET_MAKER_ID = 1
NOISE_TRADER_ID = 2
LIQUIDATION_BOT_ID = 3
SMART_TAKER_ID = 4
n_agents = 5

kernel = Kernel(n_agents=n_agents)
# the taker is faster than the MM, which (together with SmartMM.ref_lag) is its edge
kernel.set_compute_delay(MARKET_MAKER_ID, dt.timedelta(milliseconds=5))
kernel.set_compute_delay(SMART_TAKER_ID, dt.timedelta(milliseconds=1))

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

market_maker = SmartMM(
    my_id=MARKET_MAKER_ID,
    exchange_id=EXCHANGE_ID,
    kernel=kernel,
    oracle=oracle,
    tick_size=tick_size,
    quote_size=order_size,
    max_inventory=10 * order_size,
    skew_ticks=5,  # ticks of quote shift at |inventory| = max_inventory
    n_levels=5,
    half_spread_ticks=1,
    level_gap_ticks=2,
    ref_lag=dt.timedelta(seconds=1),
    refresh_interval=dt.timedelta(seconds=1),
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

smart_taker = SmartTaker(
    my_id=SMART_TAKER_ID,
    exchange_id=EXCHANGE_ID,
    kernel=kernel,
    book=book,
    oracle=oracle,
    threshold_ticks=3,
    max_order_size=5 * order_size,
    max_inventory=20 * order_size,
    poll_interval=dt.timedelta(milliseconds=100),
)

# list order must match the ids above
kernel.set_agents([exchange, market_maker, noise_trader, liquidation_bot, smart_taker])
print("Executing discrete-event simulation...")
kernel.run(start_time, stop_time, progress_bar=True)
print("Simulation complete. All CSV tapes and execution reports flushed.")
