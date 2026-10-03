"""Historical-data validation for the CALM exchange.

Replays a recorded Kraken level-3 (order-by-order) event stream through
the real ``Exchange`` and measures how far the exchange's book drifts from
(a) the exchange's own periodic snapshots and (b) a plain reference
reconstruction of the same events.

Modules
-------
kraken_l3   load one day of the Kraken L3 parquet files into a flat table
refbook     minimal order-book reconstruction used as the reference
replay      drive ``Exchange`` with the historical events, two modes
metrics     checkpoint comparisons and the summary report
run_replay  command-line entry point

Run ``python -m tests.history_replay.run_replay --help``.
"""
