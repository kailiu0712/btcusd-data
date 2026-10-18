"""
The SmartMM market of ``main.py``, made configurable for the experiments
(the counterpart of simulator-SantaFe's ``main.py``).

    python tools/run_sim.py --scenario none --days 1 --out results/stylized_facts_24h/coinbase_sol
    python tools/run_sim.py --scenario single --size-x 0.001 --duration-s 300 --seed 42 --out ...

Agents and parameters are those of ``main.py`` (SmartMM ladder quoting around a
historical oracle, noise trader, SmartTaker, same compute delays); the oracle
is the real Coinbase SOL mid of ``inputs/ref_mid_coinbase_sol.csv``
(``tools/make_inputs.py``).  ``main.py``'s ``LiquidationBot`` is replaced by
``TWAPScheduleBot``, which records the pre-trade quotes and fills of every
child so the impact analysis can measure each metaorder.

Only the noise trader draws random numbers, so a run and its
``--no-liquidation`` twin with the same seed receive identical noise flow and
are identical until the first child order.

Writes into ``--out``: ``message.csv`` (the exchange's LOBSTER tape),
``metaorders.csv``, ``children.csv``, ``fills.csv``, ``unfilled.csv`` and
``meta.json``.  Metaorder sizes are in q0 orders (``meta.json``:
``daily_volume_lots`` is in the same unit); the exchange lot is 0.01 SOL.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.noise_trader import NoiseTrader  # noqa: E402
from agent.smart_mm import SmartMM  # noqa: E402
from agent.smart_taker import SmartTaker  # noqa: E402
from agent.twap_scheduler import Metaorder, TWAPScheduleBot  # noqa: E402
from exchange import Exchange, Side  # noqa: E402
from kernel import Kernel  # noqa: E402
from oracle.historical import HistoricalOracle  # noqa: E402

REF_T0 = dt.datetime(2026, 8, 24, 0, 0, 0)   # t_s = 0 of inputs/ref_mid_<pair>.csv

parser = argparse.ArgumentParser(description="SmartMM market, optionally with TWAP liquidations.")
parser.add_argument("--pair", default="coinbase_sol", choices=["coinbase_sol"],
                    help="the market of main.py is Coinbase SOL")
parser.add_argument("--scenario", default="none", choices=["none", "single", "campaign"],
                    help="none: background market only; single: one TWAP sell (--size-x, "
                         "--duration-s); campaign: 5 rounds of TWAP sells (--campaign-id)")
parser.add_argument("--days", type=float, default=1.0, help="run length for --scenario none")
parser.add_argument("--seed", type=int, default=42)
parser.add_argument("--start", default="2026-08-24T01:15:00",
                    help="simulation start (UTC); the oracle replays the real mid from here")
parser.add_argument("--size-x", type=float, help="single: sell size as a fraction of daily volume")
parser.add_argument("--duration-s", type=float, help="single: TWAP duration (s)")
parser.add_argument("--campaign-id", type=int, help="campaign: 0-5, see schedule_campaign")
parser.add_argument("--no-liquidation", action="store_true",
                    help="build the schedule but send no orders: the counterfactual run")
parser.add_argument("--book-levels", type=int, default=0,
                    help="also write the exchange's LOBSTER orderbook file with this many levels")
parser.add_argument("--out", help="output directory (default results/<scenario>/<pair>)")
parser.add_argument("--progress", action="store_true")
args = parser.parse_args()

seed = args.seed
rng = np.random.default_rng(seed)
start_time = dt.datetime.fromisoformat(args.start)

# market parameters of main.py (from Kai's Coinbase SOL/USD analysis)
tick_size = 0.01
lot_size = 0.01
order_size = 26.06        # q0
trade_rate = 0.412219     # mu per side
daily_volume_lots = 2.0 * trade_rate * 86400   # background market-order volume a day, in q0 orders

ref = pd.read_csv(ROOT / "inputs" / f"ref_mid_{args.pair}.csv")
offset_s = (start_time - REF_T0).total_seconds()
oracle = HistoricalOracle(ref.t_s.to_numpy() - offset_s, ref.mid.to_numpy())
oracle.initialize(start_time)


def lots_of(x: float) -> int:
    return max(1, int(round(x * daily_volume_lots)))


def schedule_single() -> list[Metaorder]:
    """One TWAP sell after a 5 min warm-up; the run lasts 30 min."""
    lots = lots_of(args.size_x)
    s = start_time + dt.timedelta(minutes=5)
    return [Metaorder(0, Side.SELL, s, args.duration_s, lots, lots,
                      {"size_x": args.size_x, "duration_s": args.duration_s})]


CAMPAIGNS = [(x, wait) for x in (0.001, 0.005) for wait in (0.0, 300.0, 1200.0)]


def schedule_campaign() -> list[Metaorder]:
    """5 rounds of T = 300 s TWAP sells of size x, `wait` seconds apart, from
    10 min after the start; the run ends 15 min after the last round."""
    x, wait = CAMPAIGNS[args.campaign_id]
    t, out = start_time + dt.timedelta(minutes=10), []
    for r in range(5):
        out.append(Metaorder(r, Side.SELL, t, 300.0, lots_of(x), lots_of(x),
                             {"campaign": args.campaign_id, "round": r + 1, "size_x": x, "wait_s": wait}))
        t += dt.timedelta(seconds=300.0 + wait)
    return out


if args.scenario == "single":
    metaorders = schedule_single()
    stop_time = start_time + dt.timedelta(minutes=30)
elif args.scenario == "campaign":
    metaorders = schedule_campaign()
    stop_time = metaorders[-1].start + dt.timedelta(seconds=300.0 + 15 * 60)
else:
    metaorders = []
    stop_time = start_time + dt.timedelta(days=args.days)

out_dir = Path(args.out) if args.out else ROOT / "results" / args.scenario / args.pair
out_dir.mkdir(parents=True, exist_ok=True)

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
    book_levels=args.book_levels,
    spill_dir=out_dir,
    msg_filename="message.csv",
    orderbook_filename="orderbook.csv",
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
    skew_ticks=5,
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
liquidation_bot = TWAPScheduleBot(
    my_id=LIQUIDATION_BOT_ID,
    exchange_id=EXCHANGE_ID,
    kernel=kernel,
    book=book,
    metaorders=[] if args.no_liquidation else metaorders,
    unit_size=order_size,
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

kernel.set_agents([exchange, market_maker, noise_trader, liquidation_bot, smart_taker])
print(f"Executing discrete-event simulation: SmartMM {args.pair}, {args.scenario}, "
      f"{(stop_time - start_time).total_seconds() / 60:g} min, {len(metaorders)} metaorders...", flush=True)
kernel.run(start_time, stop_time, progress_bar=args.progress)

# the exchange writes message.csv (and orderbook.csv) itself on kernel stop
pd.DataFrame([{"meta_id": m.meta_id, "side": m.side.name, "start": m.start,
               "duration_s": m.duration_s, "lots": m.lots, "n_children": m.n_children,
               **m.tags} for m in metaorders]).to_csv(out_dir / "metaorders.csv", index=False)
pd.DataFrame(liquidation_bot.children).to_csv(out_dir / "children.csv", index=False)
pd.DataFrame(liquidation_bot.fills).to_csv(out_dir / "fills.csv", index=False)
pd.DataFrame(liquidation_bot.unfilled).to_csv(out_dir / "unfilled.csv", index=False)
ref_stop = oracle.get_price(stop_time)
meta = {"model": "smart_mm", "pair": args.pair, "scenario": args.scenario, "seed": seed,
        "liquidation": not args.no_liquidation,
        "start_time": start_time.isoformat(), "stop_time": stop_time.isoformat(),
        "tick_size": tick_size, "price_unit": 1.0, "lot_size": lot_size, "q0": order_size,
        "trade_rate": trade_rate, "lots_unit": "q0 orders (metaorders, daily_volume_lots)",
        "daily_volume_lots": daily_volume_lots, "init_price": oracle.get_price(start_time),
        "depth_ticks": 100, "oracle": f"inputs/ref_mid_{args.pair}.csv",
        "mm_inventory": market_maker.inventory,
        "mm_mtm_pnl": market_maker.cash + market_maker.inventory * ref_stop,
        "taker_inventory": smart_taker.inventory,
        "taker_mtm_pnl": smart_taker.cash + smart_taker.inventory * ref_stop}
(out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
print(f"Outputs written to '{out_dir}'.", flush=True)
