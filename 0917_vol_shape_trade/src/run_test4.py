"""
Driver for TEST 4.

Separate from ``run_all.py`` on purpose.  Test 4 visits **every** coherent book
state rather than a sample of them - 23 M packet closes on Kraken BTC alone -
because gross arrival and cancellation cannot be recovered from a subsample:
an add and a cancel between two sampled states net out and vanish.  That costs
minutes rather than seconds, so it runs on its own and caches its result; the
existing three tests are untouched and still run in about three.

    python src/run_test4.py           # use the cache if present
    python src/run_test4.py --fresh   # recompute

Outputs
    tables/level_flow_rates.csv
    tables/level_flow_rates_hourly.csv
    tables/level_flow_diagnostics.csv
    figures/level_flow_raw_<key>.png
    figures/level_flow_standardized_<key>.png
    figures/level_flow_hourly_<key>.png
    figures/compare_level_flow.png
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import vsconfig as C          # noqa: E402
import figures_flow as FF     # noqa: E402
import test4_flow as T4       # noqa: E402


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _save(df: pd.DataFrame, name: str):
    path = C.TAB_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        df.to_csv(path, index=False)
    except PermissionError:
        log(f"  ! {name} is open in another program - kept the old copy")
        return None
    return path


def load(ds: C.Dataset, use_cache: bool = True):
    tab_p = C.CACHE_DIR / f"{ds.key}__flow.parquet"
    hr_p = C.CACHE_DIR / f"{ds.key}__flow_hourly.parquet"
    dg_p = C.CACHE_DIR / f"{ds.key}__flow_diag.json"
    if use_cache and tab_p.exists() and hr_p.exists() and dg_p.exists():
        log(f"{ds.key}: cache hit")
        return (pd.read_parquet(tab_p), pd.read_parquet(hr_p),
                json.loads(dg_p.read_text(encoding="utf-8")))

    log(f"{ds.key}: walking every coherent book state ({ds.feed})")
    tab, hourly, diag = T4.run(ds)
    log(f"{ds.key}: {diag['states']:,} states in {diag['seconds']:.0f}s; "
        f"{diag['matched_share_of_traded_qty']:.1%} of traded quantity matched "
        f"to a passive removal")
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tab.to_parquet(tab_p, index=False)
    hourly.to_parquet(hr_p, index=False)
    dg_p.write_text(json.dumps(diag, indent=2, default=str), encoding="utf-8")
    return tab, hourly, diag


def main(use_cache: bool = True) -> None:
    for d in (C.FIG_DIR, C.TAB_DIR, C.LOG_DIR, C.CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)

    tabs, hrs, diags = {}, {}, []
    for ds in C.DATASETS:
        tab, hourly, diag = load(ds, use_cache)
        tabs[ds.key], hrs[ds.key] = tab, hourly
        diags.append({"exchange": ds.exchange, "asset": ds.asset,
                      "feed": ds.feed, **diag})

    _save(pd.concat(tabs.values(), ignore_index=True), "level_flow_rates.csv")
    _save(pd.concat(hrs.values(), ignore_index=True),
          "level_flow_rates_hourly.csv")
    _save(pd.DataFrame(diags), "level_flow_diagnostics.csv")
    log("tables written")

    for ds in C.DATASETS:
        k = ds.key
        FF.raw_flow_figure(ds, tabs[k], C.FIG_DIR / f"level_flow_raw_{k}.png")
        FF.standardized_figure(ds, tabs[k],
                               C.FIG_DIR / f"level_flow_standardized_{k}.png")
        FF.hourly_figure(ds, hrs[k], tabs[k],
                         C.FIG_DIR / f"level_flow_hourly_{k}.png")
        log(f"{k}: figures written")
    FF.compare_figure(tabs, C.FIG_DIR / "compare_level_flow.png")
    log("comparison figure written")

    import summarize_flow
    summarize_flow.write(tabs, hrs, diags)
    log("summary.md section written")


if __name__ == "__main__":
    main(use_cache="--fresh" not in sys.argv)
