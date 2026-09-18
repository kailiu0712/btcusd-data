"""
Driver for TEST 5 - Cont-Stoikov-Talreja arrival and cancellation rates.

    python src/run_test5.py           # use the cache if present
    python src/run_test5.py --fresh   # recompute

Outputs
    tables/cst_rates.csv          lambda(i), theta(i), Q_i, per side and distance
    tables/cst_parameters.csv     k, alpha, mu, S_l, S_m, S_c, diagnostics
    figures/cst_rates_<key>.png   the paper's Figure 1, per dataset
    figures/compare_cst_rates.png all four, plus the paper's own numbers
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import figures_cst as FC      # noqa: E402
import test5_cst as T5        # noqa: E402
import vsconfig as C          # noqa: E402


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
    tab_p = C.CACHE_DIR / f"{ds.key}__cst.parquet"
    dg_p = C.CACHE_DIR / f"{ds.key}__cst_diag.json"
    if use_cache and tab_p.exists() and dg_p.exists():
        log(f"{ds.key}: cache hit")
        return pd.read_parquet(tab_p), json.loads(dg_p.read_text(encoding="utf-8"))

    log(f"{ds.key}: estimating CST rates ({ds.feed})")
    tab, diag = T5.run(ds)
    log(f"{ds.key}: {diag['states']:,} states in {diag['wall_seconds']:.0f}s; "
        f"alpha = {diag['power_law_alpha']:.2f}, "
        f"mu = {diag['mu_per_min']:.2f}/min, "
        f"opposite quote moved on {diag['opposite_quote_moved_share']:.1%} of "
        f"side-transitions")
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tab.to_parquet(tab_p, index=False)
    dg_p.write_text(json.dumps(diag, indent=2, default=str), encoding="utf-8")
    return tab, diag


def main(use_cache: bool = True) -> None:
    for d in (C.FIG_DIR, C.TAB_DIR, C.LOG_DIR, C.CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)

    tabs, diags = {}, {}
    for ds in C.DATASETS:
        tab, diag = load(ds, use_cache)
        # The fit is cheap and the rates are not, so it is always redone from
        # the loaded table - a cached diagnostic never carries a stale fit.
        tabs[ds.key], diags[ds.key] = tab, T5.refit(tab, diag)
        if diags[ds.key]["power_law_alpha_at_search_edge"]:
            log(f"  ! {ds.key}: power-law alpha hit the edge of the search "
                f"range; reported as censored, not as an estimate")

    _save(pd.concat(tabs.values(), ignore_index=True), "cst_rates.csv")
    _save(pd.DataFrame(list(diags.values())), "cst_parameters.csv")
    log("tables written")

    for ds in C.DATASETS:
        FC.cst_figure(ds, tabs[ds.key], diags[ds.key],
                      C.FIG_DIR / f"cst_rates_{ds.key}.png")
        log(f"{ds.key}: figure written")
    FC.compare_figure(tabs, diags, C.FIG_DIR / "compare_cst_rates.png")
    log("comparison figure written")

    import summarize_cst
    summarize_cst.write(tabs, diags)
    log("summary.md section written")


if __name__ == "__main__":
    main(use_cache="--fresh" not in sys.argv)
