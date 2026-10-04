"""History replay tests (sponsor item B: historical data validation).

Part 1 - synthetic feeds: each test builds a tiny Kraken-style event table in
memory, replays it through the real Exchange and checks the comparison
machinery itself.  If the feed is self-consistent the exchange must agree
with the reference book exactly, and in taker mode the exchange must
reproduce the feed's trades.

Part 2 - real data: tests/fixtures/kraken_l3/SOL_USD_2026-08-04_1715-1850.parquet
(git LFS, 9.6 MB, 271k events, 95 minutes with two snapshot blocks) is
replayed in both modes and the headline numbers from
docs/historical_validation.md are asserted.  Skipped when the fixture has
not been pulled (`git lfs pull`) or pyarrow is missing.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.history_replay.kraken_l3 import feed_order_stats, from_dataframe, load_day  # noqa: E402
from tests.history_replay.metrics import summarize, to_markdown  # noqa: E402
from tests.history_replay.refbook import RefBook  # noqa: E402
from tests.history_replay.replay import group_trades, run_replay  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "kraken_l3" / "SOL_USD_2026-08-04_1715-1850.parquet"


def _fixture_available() -> bool:
    if not FIXTURE.exists() or FIXTURE.stat().st_size < 1_000_000:
        return False  # missing, or still a git-lfs pointer file
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        return False
    return True

T0 = pd.Timestamp("2026-07-04 17:00:00", tz="UTC").value  # ns


def feed(rows):
    """rows: (offset_us, event_type, side, price, qty, order_id, trade_id)"""
    recs = []
    for k, (us, et, side, price, qty, oid, tid) in enumerate(rows):
        ts = T0 + int(us) * 1000
        recs.append(dict(symbol="SOL_USD", received_at_ns=ts + k, exchange_timestamp=pd.Timestamp(ts, tz="UTC"),
                         event_timestamp=pd.Timestamp(ts, tz="UTC"), event_type=et, side=side,
                         price=float(price), qty=float(qty), order_id=oid, trade_id=tid, ord_type=None))
    df = pd.DataFrame(recs)
    df["trade_id"] = df["trade_id"].astype("Int64")
    return from_dataframe(df)


SNAP = [
    (0, "snapshot", "buy", 81.00, 5.0, "B1", None),
    (0, "snapshot", "buy", 80.99, 3.0, "B2", None),
    (0, "snapshot", "sell", 81.02, 2.0, "A1", None),
    (0, "snapshot", "sell", 81.02, 4.0, "A2", None),
    (0, "snapshot", "sell", 81.03, 7.0, "A3", None),
]


def test_refbook_semantics():
    rb = RefBook()
    rb.add("x", 1, 81.0, 2.0, 1)
    rb.add("x", 1, 81.0, 2.0, 1)  # identical -> duplicate, not double counted
    assert rb.counts["add_duplicate"] == 1 and rb.bids[8100] == rb.to_lots(2.0)
    rb.modify("x", 1, 81.0, 0.5, 1)  # absolute new qty
    assert rb.bids[8100] == rb.to_lots(0.5)
    rb.delete("x")
    assert not rb.bids and rb.counts["delete"] == 1
    rb.delete("x")
    assert rb.counts["delete_unknown"] == 1


def test_mirror_mode_exchange_tracks_reference_exactly():
    t = feed(SNAP + [
        (1_000, "add", "buy", 81.01, 1.0, "B3", None),
        (2_000, "modify", "sell", 81.03, 6.0, "A3", None),
        (3_000, "delete", "buy", 80.99, 3.0, "B2", None),
        (4_000, "add", "sell", 81.05, 1.0, "A4", None),
        (2_000_000, "add", "buy", 80.90, 1.0, "B4", None),  # 2 s later: forces a sample
    ])
    res = run_replay(t, mode="mirror", sample_s=1.0)
    s = summarize(res)
    q = s["exchange_vs_refbook_1s"]
    assert q["n"] >= 1
    assert q["best_bid_agreement"] == 1.0 and q["best_ask_agreement"] == 1.0
    assert q["snapshot_mismatch_rate"] == 0.0
    assert res.exchange_counts["modify_as_cancel_replace"] == 1
    assert "rejected_cross" not in res.exchange_counts
    assert "Historical replay" in to_markdown(s)


def test_same_timestamp_reduction_applied_before_add():
    # A marketable buy that hits A1 (2.0 @ 81.02) and rests its remainder at 81.02 as a bid.
    # Kraken publishes the resting remainder 'add' and the maker 'delete' with one timestamp;
    # the loader must apply the delete first or the add would cross.
    t = feed(SNAP + [
        (1_000, "add", "buy", 81.02, 1.0, "B9", None),  # remainder (listed first, like the feed)
        (1_000, "delete", "sell", 81.02, 2.0, "A1", None),
        (1_000, "delete", "sell", 81.02, 4.0, "A2", None),
    ])
    res = run_replay(t, mode="mirror")
    assert "rejected_cross" not in res.exchange_counts
    assert res.exchange_counts["add"] == 1 and res.exchange_counts["delete"] == 2


def test_group_trades_pairs_a_sweep_across_microseconds():
    t = feed(SNAP + [
        (1_000, "trade", "buy", 81.02, 6.0, None, 1),  # takes A1 + A2
        (1_001, "trade", "buy", 81.03, 1.0, None, 2),  # part of A3, next microsecond
        (1_002, "delete", "sell", 81.02, 0.0, "A1", None),
        (1_002, "delete", "sell", 81.02, 0.0, "A2", None),
        (1_002, "modify", "sell", 81.03, 6.0, "A3", None),
    ])
    groups, exec_at, skip = group_trades(t)
    assert len(groups) == 1
    g = groups[0]
    assert len(g.rows) == 2 and len(g.maker_rows) == 3
    assert g.exec_row == g.rows[0] and len(skip) == 3


def test_taker_mode_reproduces_fills_and_makers():
    t = feed(SNAP + [
        (1_000, "trade", "buy", 81.02, 6.0, None, 1),
        (1_001, "trade", "buy", 81.03, 1.0, None, 2),
        (1_002, "delete", "sell", 81.02, 0.0, "A1", None),
        (1_002, "delete", "sell", 81.02, 0.0, "A2", None),
        (1_002, "modify", "sell", 81.03, 6.0, "A3", None),
        (2_000_000, "add", "buy", 80.90, 1.0, "B4", None),
    ])
    res = run_replay(t, mode="taker", sample_s=1.0)
    chk = [c for c in res.trade_checks if not c.unmatched]
    assert len(chk) == 1
    c = chk[0]
    assert c.price_match and c.qty_match and c.maker_match == 1.0
    assert c.trade_at_best is True
    assert res.exchange_counts["skipped_maker_event"] == 3
    s = summarize(res)
    assert s["trades"]["price_agreement"] == 1.0 and s["trades"]["qty_agreement"] == 1.0
    # after the skipped maker events the exchange and the reference agree again
    assert s["exchange_vs_refbook_1s"]["snapshot_mismatch_rate"] == 0.0


def test_snapshot_checkpoint_measures_drift_and_resyncs():
    t = feed(SNAP + [
        (1_000, "add", "buy", 81.01, 1.0, "B3", None),
        # second snapshot 60 s later that does NOT contain B3 (as if lost in a feed gap)
        (60_000_000, "snapshot", "buy", 81.00, 5.0, "B1", None),
        (60_000_000, "snapshot", "sell", 81.02, 6.0, "A5", None),
        (61_000_000, "add", "buy", 80.95, 1.0, "B7", None),
    ])
    res = run_replay(t, mode="mirror")
    cps = [c for c in res.checkpoints if c.kind == "snapshot" and c.who == "exchange"]
    assert len(cps) == 1
    c = cps[0]
    assert c.best_bid_a == 8101 and c.best_bid_b == 8100  # drift seen
    assert c.gap_s == pytest.approx(60.0 - 0.001, abs=1e-6)
    # after resync the exchange holds exactly the second snapshot
    assert res.n_snapshots == 2


# ---------------------------------------------------------------------------
# Part 2: the recorded Kraken day


real_day = pytest.mark.skipif(not _fixture_available(),
                              reason="LFS fixture not pulled (git lfs pull) or pyarrow missing")


@pytest.fixture(scope="module")
def day():
    return load_day(FIXTURE)


@real_day
def test_real_day_feed_is_ordered(day):
    f = feed_order_stats(day)
    assert f["book_out_of_order"] == 0 and f["trade_out_of_order"] == 0
    assert f["trade_duplicates_dropped"] == 97  # re-sent on resubscribe, see kraken_l3.py
    assert day.n == 271_105 - 97


@real_day
def test_real_day_mirror_mode_exchange_equals_reference(day):
    res = run_replay(day, mode="mirror", sample_s=1.0)
    s = summarize(res)
    q = s["exchange_vs_refbook_1s"]
    assert q["n"] > 5_000
    assert q["best_bid_agreement"] == 1.0 and q["best_ask_agreement"] == 1.0
    assert q["spread_agreement"] == 1.0
    assert q["snapshot_mismatch_rate"] == 0.0
    assert "rejected_cross" not in res.exchange_counts
    assert "rejected_increment" not in res.exchange_counts
    # one Kraken snapshot after a 4.3 s reconnect gap: best quotes still agree
    k = s["exchange_vs_snapshot"]
    assert k["n"] == 1 and k["best_bid_agreement"] == 1.0 and k["best_ask_agreement"] == 1.0
    assert k["gap_before_snapshot_s_max"] < 5


@real_day
def test_real_day_taker_mode_reproduces_kraken_fills(day):
    res = run_replay(day, mode="taker", sample_s=1.0)
    s = summarize(res)
    tr = s["trades"]
    assert tr["groups_executed"] > 700
    assert tr["price_agreement"] >= 0.98
    assert tr["qty_agreement"] == 1.0
    assert tr["maker_identity_agreement"] >= 0.98
    assert tr["vwap_abs_err_ticks"] < 0.05
    assert s["exchange_vs_refbook_1s"]["best_bid_agreement"] >= 0.995
