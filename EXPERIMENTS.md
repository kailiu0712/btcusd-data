# Experiments (SmartMM market, Coinbase SOL)

The analysis pipeline of `simulator-SantaFe` (stylized facts and the impact
grid) run on this branch's SmartMM market.  `kernel.py`, `exchange.py`,
`main.py` and the existing agents are unchanged; everything below is added.

## Layout

| path | role |
|---|---|
| `tools/make_inputs.py` | builds `inputs/`: SantaFe's calibrated tables, the real Coinbase SOL mid for the oracle (`ref_mid_coinbase_sol.csv`, 2026-08-24 01:12 to 08-26 23:59 UTC), and the real ACF, daily volatility and spread distribution for comparison |
| `tools/run_sim.py` | the market of `main.py` (SmartMM, noise trader, SmartTaker, same parameters and compute delays, historical oracle) with SantaFe's options: `--scenario none / single / campaign`, `--seed`, `--no-liquidation`, `--out` |
| `agent/twap_scheduler.py` | SantaFe's `TWAPScheduleBot`, reading the pre-trade quotes from the exchange's `BookView` (this exchange has no snapshot request); schedule lots are q0 orders (26.06 SOL) |
| `analysis/tape.py`, `analysis/impact_grid.py` | copied unchanged from SantaFe |
| `analysis/stylized_facts.py` | rebuilds the table and figure set of SantaFe's `results/archive/stylized_facts_24h/<pair>` from a run's message tape |
| `tools/run_queue.py`, `tools/queues/impact_grid.txt` | SantaFe's queue runner; the same 164-job grid with `tools/run_sim.py` in place of `main.py` |

## Runs

```bash
python tools/make_inputs.py

python tools/run_sim.py --scenario none --days 1 --seed 42 --out results/stylized_facts_24h/coinbase_sol
python -m analysis.stylized_facts

python tools/run_queue.py tools/queues/impact_grid.txt --jobs 6   # 4 seeds x (baseline + 8 sizes x 5 durations)
python -m analysis.impact_grid
```

Every run starts at 2026-08-24 01:15 UTC (as in `main.py`); the oracle replays
the real mid from that clock time.  Only the noise trader is random, so a run
and its `--no-liquidation` twin with the same seed are identical until the
first child order (checked per run by the impact analysis).  A 30-minute run
takes about 4 s, a 24-hour run a few minutes.

`daily_volume_lots` in `meta.json` and the metaorder `lots` are q0 orders, so
`x = Q / V_D` means the same as in SantaFe (V_D = 2 mu 86400 q0).  The
exchange lot is 0.01 SOL, as in `main.py`.

Note: `tests/test_book_view.py::test_view_has_no_mutating_public_api` fails on
the upstream branch as cloned (`BookView.size_at_ticks` is missing from the
test's whitelist); the other 62 tests pass.
