# CALM: Coinbase Agent-based Liquidation & Market Simulator

## Development Guide

### Installation & Environment Setup

This project uses [uv](https://docs.astral.sh/uv/) for Python environment and dependency management.
```bash
uv sync # sync dependencies and environment
uv add matplotlib # (optional) add new dependency
uv run main.py # (optional) pass custom arguments (e.g., --seed 42)
```

### Development Workflow

`main.py` serves as a baseline script demonstrating the workflow:

1. Initialize the `Kernel` engine.
2. Instantiate agent objects.
3. Register agents with `kernel.set_agents(agents)`.
4. Run the simulation over the defined time horizon.
5. Extract the execution tape from the `Exchange` agent.
6. Conduct analysis on the resulting market events.

### Guidelines & Rules

- Agent Extensions: You are encouraged to modify, create, or remove agent implementations inside the `agent/` directory.
- Core Files: Please **do not** modify `exchange.py` or `kernel.py`, as they define the foundational simulation mechanics and matching engine.
- Experiments: Avoid scattering standalone experimental scripts across the root directory. Use Jupyter notebooks for ad-hoc analysis and parameter exploration.
- Git Hygiene: Please **do not** commit raw data files, simulation outputs, or any Jupyter Notebooks (`*.ipynb`). Ensure all exploratory notebooks remain strictly local.

## TODO

- Simulator Kernel
    - [x] Speed Improvement
- Exchange
    - [x] Easy Orderbook View
    - Tests
        - [x] Conformance Tests
        - [x] History Replay Tests
    - Output Tapes
        - [x] LOBSTER Message Tape
        - [x] LOBSTER Orderbook Snapshot Tape
        - [ ] Liquidation Result Tape
    - Testing Liquidation Agent
        - [ ] Almgren-Chriss
        - [ ] TWAP
- Market Structure Design
    - Baseline
        - [x] Extended Santa Fe
        - [ ] State-Dependent Santa Fe
        - [ ] Hawkes Santa Fe
- Documentation
    - [x] Component-Level Design
    - [ ] Calibration Methodology
    - [x] Exchange Rules
    - [x] Market Structure Design
    - [x] Output Tape Schema
