"""Turn a ``ReplayResult`` into numbers, a Markdown report and charts.

Metric definitions (all per day, see docs/historical_validation.md)
-------------------------------------------------------------------
best bid/ask agreement      share of checkpoints where the exchange's best
                            bid (ask) equals the reference's, plus the mean
                            absolute difference in ticks when it does not
spread reconstruction error mean |spread_exchange - spread_reference| in ticks
depth error by level        for level k = 1..N on each side: mean absolute
                            and mean relative error of resting lots, and the
                            share of checkpoints where the level's *price*
                            agrees
snapshot mismatch rate      (orders only in one book + orders with a
                            different price/qty) / orders in the reference,
                            restricted to the snapshot's 100-level window
                            (Kraken sends no delete for orders leaving it)
trade price agreement       mirror: share of historical trades whose price
                            equals the exchange's best opposite quote;
                            taker: share of trade groups whose fill price set
                            equals Kraken's
trade quantity agreement    taker: share of groups filled to the same total
maker identity agreement    taker: share of maker orders the exchange filled
                            that Kraken also filled (price-time priority test)
event quality counts        duplicates, unknown ids (missing history),
                            out-of-order timestamps, rejections, unprocessed
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from statistics import mean

import numpy as np

from .replay import Checkpoint, ReplayResult

CLEAN_GAP_S = 1.0  # a snapshot is 'clean' when the book channel was silent for at most this long before it


def _depth_errors(cps: list[Checkpoint], depth: int, lot: float) -> dict:
    """Level k of the reference (B) has price p_k and size q_k.  We report
    whether A's k-th level sits at the same price, and A's resting size *at
    price p_k* against q_k (so a one-tick shift does not look like a 100% size
    error on every level)."""
    out = {}
    for side_name, side_idx in (("bid", 0), ("ask", 1)):
        abs_err, rel_err, price_ok, n = [[] for _ in range(depth)], [[] for _ in range(depth)], \
            [[] for _ in range(depth)], [0] * depth
        for c in cps:
            la, lb = c.depth_a[side_idx], c.depth_b[side_idx]
            size_a = dict(la)
            for k in range(depth):
                if k >= len(lb):
                    break
                pb, qb = lb[k]
                pa = la[k][0] if k < len(la) else None
                qa = size_a.get(pb, 0)
                price_ok[k].append(pa == pb)
                abs_err[k].append(abs(qa - qb) * lot)
                rel_err[k].append(abs(qa - qb) / qb if qb else 0.0)
                n[k] += 1
        out[side_name] = [
            {"level": k + 1, "n": n[k],
             "price_agreement": mean(price_ok[k]) if n[k] else None,
             "abs_err_units": mean(abs_err[k]) if n[k] else None,
             "rel_err": mean(rel_err[k]) if n[k] else None}
            for k in range(depth)]
    return out


def _quote_stats(cps: list[Checkpoint]) -> dict:
    if not cps:
        return {}
    gaps = [c.gap_s for c in cps if c.kind == "snapshot"]
    bb = [(c.best_bid_a, c.best_bid_b) for c in cps if c.best_bid_a is not None and c.best_bid_b is not None]
    ba = [(c.best_ask_a, c.best_ask_b) for c in cps if c.best_ask_a is not None and c.best_ask_b is not None]
    sp = [((c.best_ask_a - c.best_bid_a), (c.best_ask_b - c.best_bid_b)) for c in cps
          if None not in (c.best_bid_a, c.best_ask_a, c.best_bid_b, c.best_ask_b)]
    d = {
        "n": len(cps),
        "best_bid_agreement": mean(a == b for a, b in bb) if bb else None,
        "best_ask_agreement": mean(a == b for a, b in ba) if ba else None,
        "best_bid_abs_err_ticks": mean(abs(a - b) for a, b in bb) if bb else None,
        "best_ask_abs_err_ticks": mean(abs(a - b) for a, b in ba) if ba else None,
        "spread_abs_err_ticks": mean(abs(a - b) for a, b in sp) if sp else None,
        "spread_agreement": mean(a == b for a, b in sp) if sp else None,
        "one_side_empty": sum(1 for c in cps if None in (c.best_bid_a, c.best_ask_a)),
    }
    if gaps:
        d["gap_before_snapshot_s_p50"] = float(np.median(gaps))
        d["gap_before_snapshot_s_max"] = float(max(gaps))
    tot_b = sum(c.n_b for c in cps)
    if tot_b:
        d["snapshot_mismatch_rate"] = sum(c.n_only_a + c.n_only_b + c.n_qty_diff for c in cps) / tot_b
        d["orders_only_in_exchange"] = sum(c.n_only_a for c in cps)
        d["orders_only_in_reference"] = sum(c.n_only_b for c in cps)
        d["orders_qty_or_price_diff"] = sum(c.n_qty_diff for c in cps)
        d["orders_in_reference"] = tot_b
    return d


def _trade_stats(res: ReplayResult) -> dict:
    tc = res.trade_checks
    if not tc:
        return {}
    d = {"n": len(tc), "n_trades": sum(c.n_trades for c in tc)}
    d["stale_in_feed_gap"] = sum(c.n_trades for c in tc if c.stale)
    tc = [c for c in tc if not c.stale]
    at_best = [c.trade_at_best for c in tc if c.trade_at_best is not None]
    d["trade_at_best_quote"] = mean(at_best) if at_best else None
    d["trade_no_opposite_quote"] = sum(1 for c in tc if c.trade_at_best is None)
    if res.mode == "taker":
        ex = [c for c in tc if not c.unmatched]
        d["groups_unmatched_in_book_channel"] = sum(1 for c in tc if c.unmatched)
        d["groups_executed"] = len(ex)
        if ex:
            d["price_agreement"] = mean(c.price_match for c in ex)
            d["qty_agreement"] = mean(c.qty_match for c in ex)
            d["vwap_abs_err_ticks"] = mean(abs(c.exch_vwap - c.hist_vwap) / res.tick
                                           for c in ex if c.exch_qty > 0)
            d["fill_ratio"] = sum(c.exch_qty for c in ex) / sum(c.hist_qty for c in ex)
            mm = [c.maker_match for c in ex if c.maker_match is not None]
            d["maker_identity_agreement"] = mean(mm) if mm else None
    return d


def summarize(res: ReplayResult, feed_stats: dict | None = None, depth: int = 10) -> dict:
    snap_ex = [c for c in res.checkpoints if c.kind == "snapshot" and c.who == "exchange"]
    snap_ref = [c for c in res.checkpoints if c.kind == "snapshot" and c.who == "refbook"]
    clean_ex = [c for c in snap_ex if c.gap_s <= CLEAN_GAP_S]
    clean_ref = [c for c in snap_ref if c.gap_s <= CLEAN_GAP_S]
    samp = [c for c in res.checkpoints if c.kind == "sample"]
    s = {
        "file": Path(res.path).name, "symbol": res.symbol, "mode": res.mode,
        "events": res.n_events, "snapshots": res.n_snapshots,
        "span_hours": (res.last_ns - res.first_ns) / 3.6e12, "elapsed_s": res.elapsed_s,
        "events_per_s": res.n_events / res.elapsed_s if res.elapsed_s else None,
        "feed": feed_stats or {},
        "exchange_vs_snapshot": _quote_stats(snap_ex),
        "exchange_vs_snapshot_clean": _quote_stats(clean_ex),
        "refbook_vs_snapshot": _quote_stats(snap_ref),
        "refbook_vs_snapshot_clean": _quote_stats(clean_ref),
        "exchange_vs_refbook_1s": _quote_stats(samp),
        "depth_exchange_vs_snapshot": _depth_errors(snap_ex, depth, res.lot),
        "depth_exchange_vs_snapshot_clean": _depth_errors(clean_ex, depth, res.lot),
        "depth_exchange_vs_refbook_1s": _depth_errors(samp, depth, res.lot),
        "trades": _trade_stats(res),
        "exchange_counts": dict(res.exchange_counts),
        "refbook_counts": dict(res.refbook_counts),
    }
    return s


# ---------------------------------------------------------------------------
# report


def _pct(x):
    return "-" if x is None else f"{100 * x:.2f}%"


def _num(x, d=3):
    return "-" if x is None else f"{x:.{d}f}"


def to_markdown(s: dict) -> str:
    L = []
    L.append(f"# Historical replay — {s['symbol']} {s['file']} ({s['mode']} mode)\n")
    L.append(f"{s['events']:,} feed events, {s['snapshots']} snapshot blocks, "
             f"{s['span_hours']:.1f} h of data, replayed in {s['elapsed_s']:.0f} s "
             f"({(s['events_per_s'] or 0):,.0f} events/s).\n")
    f = s["feed"]
    if f:
        L.append("## Feed quality\n")
        L.append("| | book channel | trade channel |\n|---|---|---|")
        L.append(f"| rows | {f.get('book_rows', 0):,} | {f.get('trade_rows', 0):,} |")
        L.append(f"| out-of-order timestamps | {f.get('book_out_of_order', 0)} | {f.get('trade_out_of_order', 0)} |")
        L.append(f"| duplicate rows dropped (re-sent on resubscribe) | | {f.get('trade_duplicates_dropped', 0)} |")
        L.append(f"| collector lag p50 / p99 | {_num(f.get('book_lag_s_p50'), 2)} s / {_num(f.get('book_lag_s_p99'), 2)} s | |\n")

    def quote_table(title, d):
        if not d:
            return
        L.append(f"## {title}\n")
        L.append(f"{d['n']} checkpoints.\n")
        L.append("| metric | value |\n|---|---|")
        L.append(f"| best bid agreement | {_pct(d['best_bid_agreement'])} |")
        L.append(f"| best ask agreement | {_pct(d['best_ask_agreement'])} |")
        L.append(f"| best bid abs error (ticks) | {_num(d['best_bid_abs_err_ticks'])} |")
        L.append(f"| best ask abs error (ticks) | {_num(d['best_ask_abs_err_ticks'])} |")
        L.append(f"| spread agreement | {_pct(d['spread_agreement'])} |")
        L.append(f"| spread abs error (ticks) | {_num(d['spread_abs_err_ticks'])} |")
        if "snapshot_mismatch_rate" in d:
            L.append(f"| book-snapshot mismatch rate | {_pct(d['snapshot_mismatch_rate'])} |")
            L.append(f"| orders only in exchange / only in reference / qty-price differ | "
                     f"{d['orders_only_in_exchange']:,} / {d['orders_only_in_reference']:,} / {d['orders_qty_or_price_diff']:,} "
                     f"(of {d['orders_in_reference']:,}) |")
        if "gap_before_snapshot_s_p50" in d:
            L.append(f"| book-channel silence before snapshot, median / max | "
                     f"{d['gap_before_snapshot_s_p50']:.1f} s / {d['gap_before_snapshot_s_max']:.1f} s |")
        L.append(f"| checkpoints with an empty side | {d['one_side_empty']} |\n")

    quote_table("Exchange vs Kraken snapshots — all snapshots", s["exchange_vs_snapshot"])
    quote_table(f"Exchange vs Kraken snapshots — clean snapshots only (feed gap ≤ {CLEAN_GAP_S:g} s)", s["exchange_vs_snapshot_clean"])
    quote_table("Reference reconstruction vs Kraken snapshots — all (data-pipeline check)", s["refbook_vs_snapshot"])
    quote_table(f"Reference reconstruction vs Kraken snapshots — clean only (feed gap ≤ {CLEAN_GAP_S:g} s)", s["refbook_vs_snapshot_clean"])
    quote_table("Exchange vs reference reconstruction, sampled every second (engine-pipeline check)", s["exchange_vs_refbook_1s"])

    def depth_table(title, d):
        if not d or not d["bid"][0]["n"]:
            return
        L.append(f"## {title}\n")
        L.append("| level | bid price agreement | bid size abs err (units) | bid size rel err | ask price agreement | ask size abs err (units) | ask size rel err |")
        L.append("|---|---|---|---|---|---|---|")
        for b, a in zip(d["bid"], d["ask"]):
            L.append(f"| {b['level']} | {_pct(b['price_agreement'])} | {_num(b['abs_err_units'], 2)} | {_pct(b['rel_err'])} "
                     f"| {_pct(a['price_agreement'])} | {_num(a['abs_err_units'], 2)} | {_pct(a['rel_err'])} |")
        L.append("")

    depth_table("Depth error by level — exchange vs Kraken snapshots (all)", s["depth_exchange_vs_snapshot"])
    depth_table("Depth error by level — exchange vs Kraken snapshots (clean only)", s["depth_exchange_vs_snapshot_clean"])
    depth_table("Depth error by level — exchange vs reference, every second", s["depth_exchange_vs_refbook_1s"])

    tr = s["trades"]
    if tr:
        L.append("## Trades\n")
        L.append("| metric | value |\n|---|---|")
        L.append(f"| historical trades | {tr['n_trades']:,} |")
        L.append(f"| trades inside a feed gap (book stale > 2 s, excluded below) | {tr['stale_in_feed_gap']:,} |")
        L.append(f"| trade price == exchange best opposite quote | {_pct(tr['trade_at_best_quote'])} |")
        L.append(f"| trades with no opposite quote in exchange | {tr['trade_no_opposite_quote']} |")
        if s["mode"] == "taker":
            L.append(f"| trade groups (sweeps: consecutive same-side trades within 5 ms) | {tr['n']:,} |")
            L.append(f"| groups executed / unmatched in book channel | {tr['groups_executed']:,} / {tr['groups_unmatched_in_book_channel']:,} |")
            if tr.get("groups_executed"):
                L.append(f"| price agreement (same set of fill prices) | {_pct(tr['price_agreement'])} |")
                L.append(f"| quantity agreement (same total filled) | {_pct(tr['qty_agreement'])} |")
                L.append(f"| fill ratio (exchange qty / Kraken qty) | {_pct(tr['fill_ratio'])} |")
                L.append(f"| VWAP abs error (ticks) | {_num(tr['vwap_abs_err_ticks'])} |")
                L.append(f"| maker identity agreement | {_pct(tr['maker_identity_agreement'])} |")
        L.append("")

    L.append("## Event counts\n")
    L.append("| exchange replay | n | | reference book | n |\n|---|---|---|---|---|")
    ec, rc = s["exchange_counts"], s["refbook_counts"]
    keys_e = sorted(ec)
    keys_r = sorted(rc)
    for k in range(max(len(keys_e), len(keys_r))):
        a = f"{keys_e[k]} | {ec[keys_e[k]]:,}" if k < len(keys_e) else " | "
        b = f"{keys_r[k]} | {rc[keys_r[k]]:,}" if k < len(keys_r) else " | "
        L.append(f"| {a} | | {b} |")
    L.append("")
    L.append("Glossary: `rejected_cross` = add that would cross our book (post-only rejection); "
             "`rejected_increment` = price/qty off the tick/lot grid; `*_unknown` = modify/delete for an id we never saw "
             "(outside the 100-level window when placed); `add_duplicate` = identical add for a live id; "
             "`add_replace` = add for a live id at a new price/qty; `modify_as_cancel_replace` = the exchange has no amend; "
             "`skipped_maker_event` = taker mode, the exchange's own match already produced this book event; "
             "`reconciled_cancel` / `reconciled_replace` = taker mode, the engine filled a different order than Kraken did, "
             "so the maker's post-trade state from the feed was enforced; "
             "`trade_unmatched` = no maker event found for the trade in the book channel; "
             "`before_first_snapshot` = events skipped because no snapshot had defined the book yet; "
             "`requeued_for_priority` = younger orders re-submitted behind an older order that re-entered the window.")
    return "\n".join(L) + "\n"


def write_report(s: dict, out_dir: str | Path) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(json.dumps(s, indent=2, default=float))
    (out / "report.md").write_text(to_markdown(s))


def plot(res: ReplayResult, s: dict, out_dir: str | Path, depth: int = 10) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out = Path(out_dir)
    cps = [c for c in res.checkpoints if c.kind == "sample"]
    if cps:
        t = np.array([c.exch_ns for c in cps]) / 1e9
        t = (t - t[0]) / 3600
        bid_err = np.array([abs(c.best_bid_a - c.best_bid_b) if None not in (c.best_bid_a, c.best_bid_b) else np.nan for c in cps])
        ask_err = np.array([abs(c.best_ask_a - c.best_ask_b) if None not in (c.best_ask_a, c.best_ask_b) else np.nan for c in cps])
        fig, ax = plt.subplots(2, 1, figsize=(9, 5), sharex=True)
        ax[0].plot(t, bid_err, lw=0.6, label="best bid |Δ| ticks")
        ax[0].plot(t, ask_err, lw=0.6, label="best ask |Δ| ticks", alpha=0.7)
        ax[0].set_ylabel("ticks")
        ax[0].legend(loc="upper right", fontsize=8)
        ax[0].set_title(f"{res.symbol} {Path(res.path).name}: exchange vs reference book, every second")
        mism = np.array([(c.n_only_a + c.n_only_b + c.n_qty_diff) / c.n_b if c.n_b else np.nan for c in cps])
        ax[1].plot(t, 100 * mism, lw=0.6, color="tab:red")
        ax[1].set_ylabel("order mismatch %")
        ax[1].set_xlabel("hours since first snapshot")
        for a in ax:
            a.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(out / "1_quote_drift.png", dpi=130)
        plt.close(fig)

    d = s["depth_exchange_vs_snapshot"]
    if d and d["bid"][0]["n"]:
        fig, ax = plt.subplots(1, 2, figsize=(9, 3.4))
        lv = [r["level"] for r in d["bid"]]
        ax[0].bar(np.array(lv) - 0.2, [100 * (r["price_agreement"] or 0) for r in d["bid"]], 0.4, label="bid")
        ax[0].bar(np.array(lv) + 0.2, [100 * (r["price_agreement"] or 0) for r in d["ask"]], 0.4, label="ask")
        ax[0].set_ylabel("price agreement %")
        ax[0].set_xlabel("level")
        ax[0].set_title("level price agrees with snapshot")
        ax[0].legend(fontsize=8)
        ax[1].bar(np.array(lv) - 0.2, [100 * (r["rel_err"] or 0) for r in d["bid"]], 0.4, label="bid")
        ax[1].bar(np.array(lv) + 0.2, [100 * (r["rel_err"] or 0) for r in d["ask"]], 0.4, label="ask")
        ax[1].set_ylabel("mean relative size error %")
        ax[1].set_xlabel("level")
        ax[1].set_title("resting size error vs snapshot")
        for a in ax:
            a.grid(alpha=0.3, axis="y")
        fig.tight_layout()
        fig.savefig(out / "2_depth_error.png", dpi=130)
        plt.close(fig)

    tc = [c for c in res.trade_checks if c.trade_at_best is not None and not c.stale]
    if tc:
        fig, ax = plt.subplots(figsize=(9, 3))
        t = np.array([c.us for c in tc]) / 1e6
        t = (t - t[0]) / 3600
        hit = np.array([c.trade_at_best for c in tc], dtype=float)
        w = max(1, len(hit) // 100)
        roll = np.convolve(hit, np.ones(w) / w, mode="valid")
        ax.plot(t[w - 1:], 100 * roll, lw=1)
        ax.set_ylabel("% trades at our best quote")
        ax.set_xlabel("hours")
        ax.set_ylim(0, 105)
        ax.set_title(f"trade price == exchange best opposite quote (rolling {w} trades)")
        ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(out / "3_trade_at_best.png", dpi=130)
        plt.close(fig)
