# CALM documentation

| document | answers |
|---|---|
| [exchange_rules.md](exchange_rules.md) | every validation rule, acceptance / rejection criterion, order type, matching rule and rejection reason the exchange implements — and the list of what it does not (amendments, time-in-force, reason codes) |
| [components.md](components.md) | component-level design: kernel, virtual clock and latency model, exchange agent, matching engine, order book, trading agents, calibration engine, analytics layer; responsibilities, inputs/outputs, state, assumptions, interfaces, limitations |
| [pseudocode_and_flowcharts.md](pseudocode_and_flowcharts.md) | pseudocode of the kernel loop, matching loop, order entry, cancel, market-maker cycle, execution agent and the historical replay; Mermaid flow charts; what "event time" means |
| [historical_validation.md](historical_validation.md) | replay of Kraken L3 data through the exchange: method, metrics, results for SOL/USD 2026-07-04, data findings, how to run |
| [event_tape_schema.md](event_tape_schema.md) | the LOBSTER tape we write today and the proposed authoritative event tape, liquidation tape and snapshot tape |

Code that backs the documents: `kernel.py`, `exchange.py`, `agent/`,
`recorder.py`, `tests/history_replay/` (historical replay), `tests/` (39 conformance
tests + 9 replay tests).
