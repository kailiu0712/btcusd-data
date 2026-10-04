"""Turn a ``ReplayResult`` into a summary dict and a Markdown report.

The metric definitions are in docs/historical_validation.md section 3.
"""

from __future__ import annotations

import json
from pathlib import Path
from statistics import mean, median

from .replay import DEPTH, Checkpoint, ReplayResult


def _depth_errors(cps: list[Checkpoint], lot: float) -> dict:
    """Level k of the reference (B) has price p_k and size q_k.  We report
    whether A's k-th level sits at the same price, and A's resting size *at
    price p_k* against q_k (so a one-tick shift does not look like a 100% size
    error on every level)."""
    out = {}
    for side_name, side_idx in (("bid", 0), ("ask", 1)):
        price_ok, abs_err, rel_err = ([[] for _ in range(DEPTH)] for _ in range(3))
        for c in cps:
            la, lb = c.depth_a[side_idx], c.depth_b[side_idx]
            size_a = dict(la)
            for k, (pb, qb) in enumerate(lb[:DEPTH]):
                qa = size_a.get(pb, 0)
                price_ok[k].append(k < len(la) and la[k][0] == pb)
                abs_err[k].append(abs(qa - qb) * lot)
                rel_err[k].append(abs(qa - qb) / qb if qb else 0.0)
        out[side_name] = [
            {"level": k + 1, "n": len(price_ok[k]),
             "price_agreement": mean(price_ok[k]) if price_ok[k] else None,
             "abs_err_units": mean(abs_err[k]) if price_ok[k] else None,
             "rel_err": mean(rel_err[k]) if price_ok[k] else None}
            for k in range(DEPTH)]
    return out


def _quote_stats(cps: list[Checkpoint]) -> dict:
    if not cps:
        return {}
    bb = [(c.best_bid_a, c.best_bid_b) for c in cps if None not in (c.best_bid_a, c.best_bid_b)]
    ba = [(c.best_ask_a, c.best_ask_b) for c in cps if None not in (c.best_ask_a, c.best_ask_b)]
    sp = [(c.best_ask_a - c.best_bid_a, c.best_ask_b - c.best_bid_b) for c in cps
          if None not in (c.best_bid_a, c.best_ask_a, c.best_bid_b, c.best_ask_b)]
    d = {
        "n": len(cps),
        "best_bid_agreement": mean(a == b for a, b in bb) if bb else None,
        "best_ask_agreement": mean(a == b for a, b in ba) if ba else None,
        "best_bid_abs_err_ticks": mean(abs(a - b) for a, b in bb) if bb else None,
        "best_ask_abs_err_ticks": mean(abs(a - b) for a, b in ba) if ba else None,
        "spread_agreement": mean(a == b for a, b in sp) if sp else None,
        "spread_abs_err_ticks": mean(abs(a - b) for a, b in sp) if sp else None,
    }
    gaps = [c.gap_s for c in cps if c.kind == "snapshot"]
    if gaps:
        d["gap_before_snapshot_s_p50"] = median(gaps)
        d["gap_before_snapshot_s_max"] = max(gaps)
    tot_b = sum(c.n_b for c in cps)
    if tot_b:
        only_a, only_b, diff = (sum(getattr(c, f) for c in cps) for f in ("n_only_a", "n_only_b", "n_qty_diff"))
        d.update(snapshot_mismatch_rate=(only_a + only_b + diff) / tot_b, orders_only_in_exchange=only_a,
                 orders_only_in_reference=only_b, orders_qty_or_price_diff=diff, orders_in_reference=tot_b)
    return d


def _trade_stats(res: ReplayResult) -> dict:
    tc = res.trade_checks
    if not tc:
        return {}
    d = {"n": len(tc), "n_trades": sum(c.n_trades for c in tc),
         "stale_in_feed_gap": sum(c.n_trades for c in tc if c.stale)}
    tc = [c for c in tc if not c.stale]
    at_best = [c.trade_at_best for c in tc if c.trade_at_best is not None]
    d["trade_at_best_quote"] = mean(at_best) if at_best else None
    d["trade_no_opposite_quote"] = sum(1 for c in tc if c.trade_at_best is None)
    if res.mode == "taker":
        ex = [c for c in tc if not c.unmatched]
        d["groups_unmatched_in_book_channel"] = len(tc) - len(ex)
        d["groups_executed"] = len(ex)
        if ex:
            d["price_agreement"] = mean(c.price_match for c in ex)
            d["qty_agreement"] = mean(c.qty_match for c in ex)
            d["vwap_abs_err_ticks"] = mean(abs(c.exch_vwap - c.hist_vwap) / res.tick for c in ex if c.exch_qty > 0)
            d["fill_ratio"] = sum(c.exch_qty for c in ex) / sum(c.hist_qty for c in ex)
            mm = [c.maker_match for c in ex if c.maker_match is not None]
            d["maker_identity_agreement"] = mean(mm) if mm else None
    return d


def summarize(res: ReplayResult, feed_stats: dict | None = None) -> dict:
    def cps(kind, who):
        return [c for c in res.checkpoints if c.kind == kind and c.who == who]

    snap_ex, samples = cps("snapshot", "exchange"), cps("sample", "exchange")
    return {
        "file": Path(res.path).name, "symbol": res.symbol, "mode": res.mode,
        "events": res.n_events, "snapshots": res.n_snapshots,
        "span_hours": (res.last_ns - res.first_ns) / 3.6e12, "elapsed_s": res.elapsed_s,
        "events_per_s": res.n_events / res.elapsed_s if res.elapsed_s else None,
        "feed": feed_stats or {},
        "exchange_vs_snapshot": _quote_stats(snap_ex),
        "refbook_vs_snapshot": _quote_stats(cps("snapshot", "refbook")),
        "exchange_vs_refbook_1s": _quote_stats(samples),
        "depth_exchange_vs_snapshot": _depth_errors(snap_ex, res.lot),
        "depth_exchange_vs_refbook_1s": _depth_errors(samples, res.lot),
        "trades": _trade_stats(res),
        "exchange_counts": dict(res.exchange_counts),
        "refbook_counts": dict(res.refbook_counts),
    }


# ---------------------------------------------------------------------------
# report


def _pct(x):
    return "-" if x is None else f"{100 * x:.2f}%"


def _num(x, d=3):
    return "-" if x is None else f"{x:.{d}f}"


def to_markdown(s: dict) -> str:
    L = [f"# Historical replay: {s['symbol']} {s['file']} ({s['mode']} mode)\n",
         f"{s['events']:,} feed events, {s['snapshots']} snapshot blocks, {s['span_hours']:.1f} h of data, "
         f"replayed in {s['elapsed_s']:.0f} s ({(s['events_per_s'] or 0):,.0f} events/s).\n"]

    f = s["feed"]
    if f:
        L += ["## Feed quality\n", "| | book channel | trade channel |", "|---|---|---|",
              f"| rows | {f.get('book_rows', 0):,} | {f.get('trade_rows', 0):,} |",
              f"| out-of-order timestamps | {f.get('book_out_of_order', 0)} | {f.get('trade_out_of_order', 0)} |",
              f"| duplicate rows dropped (re-sent on resubscribe) | | {f.get('trade_duplicates_dropped', 0)} |",
              f"| collector lag p50 / p99 | {_num(f.get('book_lag_s_p50'), 2)} s / {_num(f.get('book_lag_s_p99'), 2)} s | |\n"]

    def quote_table(title, d):
        if not d:
            return
        L.extend([f"## {title}\n", f"{d['n']} checkpoints.\n", "| metric | value |", "|---|---|",
                  f"| best bid agreement | {_pct(d['best_bid_agreement'])} |",
                  f"| best ask agreement | {_pct(d['best_ask_agreement'])} |",
                  f"| best bid abs error (ticks) | {_num(d['best_bid_abs_err_ticks'])} |",
                  f"| best ask abs error (ticks) | {_num(d['best_ask_abs_err_ticks'])} |",
                  f"| spread agreement | {_pct(d['spread_agreement'])} |",
                  f"| spread abs error (ticks) | {_num(d['spread_abs_err_ticks'])} |"])
        if "snapshot_mismatch_rate" in d:
            L.extend([f"| book-snapshot mismatch rate | {_pct(d['snapshot_mismatch_rate'])} |",
                  f"| orders only in exchange / only in reference / qty-price differ | "
                  f"{d['orders_only_in_exchange']:,} / {d['orders_only_in_reference']:,} / "
                  f"{d['orders_qty_or_price_diff']:,} (of {d['orders_in_reference']:,}) |"])
        if "gap_before_snapshot_s_p50" in d:
            L.append(f"| book-channel silence before snapshot, median / max | "
                     f"{d['gap_before_snapshot_s_p50']:.1f} s / {d['gap_before_snapshot_s_max']:.1f} s |")
        L.append("")

    quote_table("Exchange vs Kraken snapshots", s["exchange_vs_snapshot"])
    quote_table("Reference reconstruction vs Kraken snapshots (data-pipeline check)", s["refbook_vs_snapshot"])
    quote_table("Exchange vs reference reconstruction, sampled every second (engine-pipeline check)",
                s["exchange_vs_refbook_1s"])

    def depth_table(title, d):
        if not d or not d["bid"][0]["n"]:
            return
        L.extend([f"## {title}\n",
                  "| level | bid price agreement | bid size abs err (units) | bid size rel err "
                  "| ask price agreement | ask size abs err (units) | ask size rel err |",
                  "|---|---|---|---|---|---|---|"])
        for b, a in zip(d["bid"], d["ask"]):
            L.append(f"| {b['level']} | {_pct(b['price_agreement'])} | {_num(b['abs_err_units'], 2)} | {_pct(b['rel_err'])} "
                     f"| {_pct(a['price_agreement'])} | {_num(a['abs_err_units'], 2)} | {_pct(a['rel_err'])} |")
        L.append("")

    depth_table("Depth error by level: exchange vs Kraken snapshots", s["depth_exchange_vs_snapshot"])
    depth_table("Depth error by level: exchange vs reference, every second", s["depth_exchange_vs_refbook_1s"])

    tr = s["trades"]
    if tr:
        L += ["## Trades\n", "| metric | value |", "|---|---|",
              f"| historical trades | {tr['n_trades']:,} |",
              f"| trades inside a feed gap (book stale > 2 s, excluded below) | {tr['stale_in_feed_gap']:,} |",
              f"| trade price == exchange best opposite quote | {_pct(tr['trade_at_best_quote'])} |",
              f"| trades with no opposite quote in exchange | {tr['trade_no_opposite_quote']} |"]
        if s["mode"] == "taker":
            L += [f"| trade groups (sweeps: consecutive same-side trades within 5 ms) | {tr['n']:,} |",
                  f"| groups executed / unmatched in book channel | "
                  f"{tr['groups_executed']:,} / {tr['groups_unmatched_in_book_channel']:,} |"]
            if tr["groups_executed"]:
                L += [f"| price agreement (same set of fill prices) | {_pct(tr['price_agreement'])} |",
                      f"| quantity agreement (same total filled) | {_pct(tr['qty_agreement'])} |",
                      f"| fill ratio (exchange qty / Kraken qty) | {_pct(tr['fill_ratio'])} |",
                      f"| VWAP abs error (ticks) | {_num(tr['vwap_abs_err_ticks'])} |",
                      f"| maker identity agreement | {_pct(tr['maker_identity_agreement'])} |"]
        L.append("")

    ec, rc = s["exchange_counts"], s["refbook_counts"]
    L += ["## Event counts\n", "| counter | exchange replay | reference book |", "|---|---|---|"]
    L += [f"| {k} | {ec.get(k, 0):,} | {rc.get(k, 0):,} |" for k in sorted(ec.keys() | rc.keys())]
    return "\n".join(L) + "\n"


def write_report(s: dict, out_dir: str | Path) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(json.dumps(s, indent=2, default=float))
    (out / "report.md").write_text(to_markdown(s), encoding="utf-8")
