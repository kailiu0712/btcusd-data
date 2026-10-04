"""Historical-data validation for the CALM exchange.

Replays a recorded Kraken level-3 (order-by-order) event stream through the
real ``Exchange`` and compares it with a plain reference reconstruction of
the same events and with Kraken's own book snapshots.  Method and results:
docs/historical_validation.md.

Modules
-------
kraken_l3   load one day of the Kraken L3 parquet files into flat arrays
refbook     minimal order-book reconstruction used as the reference
replay      drive ``Exchange`` with the historical events (mirror / taker mode)
metrics     summary numbers and the Markdown report
run_replay  command-line entry point

Run ``python -m tests.history_replay.run_replay --help``.
"""
