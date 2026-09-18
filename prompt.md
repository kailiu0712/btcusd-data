Your task is to calculate results of stylized facts using the both time periods below:

The goal is to see how the stylized facts (in data\Stylized facts\prioritized_crypto_tca_stylized_facts.md) look like with real btcusd data, and whether they match the literatures.

From the stylized facts, starting from most prioritized p0, consider both feasibility with extant data and computation overhead, choose, if not all, a set that balances these factors. A 7-day run should not cost too long.  However, you should not use a time sampled approach to cut computation cost. Use all coherent events.

Build a modular framework in data\Stylized facts to achieve this, and make sure no mistake is made in the process. FOr most scenarios, event time is more reasonable than actual time. Output a set of detailed plots and tables to a result directory for me to visually see the stylized fact results. Each output should be named appropriately, distinguishing normal/stress.

The run should be runnable with a click of run in VScode, instead of terminal configuration, the configed parameters for the framework should be hard-coded into a config file to see clearly.

Use clear code structures, docstrings and crucial notations if needed. Use tqdm progress bars so I can see progress when I run manually.


normal week: July 18 - July 24
directional/stressed week: July 26 - August 2 
by July 31, options positioning had turned notably bearish, with protection against a BTC decline toward $60k becoming a prominent trade, while BTC itself sold off as July ended.


You can refer to legacy scripts in building the order book from: data\Kraken_bitcoin_l3