import datetime as dt
from unittest.mock import MagicMock

import numpy as np
import pytest

from exchange import (
    CancelOrderMsg,
    DoneMsg,
    Exchange,
    FillMsg,
    LimitOrderMsg,
    LobsterEventType,
    MarketOrderMsg,
    OrderAcceptedMsg,
    OrderRejectedMsg,
    RowRecorder,
    Side,
)

NOW = dt.datetime(2026, 1, 1, 9, 30)
ALICE, BOB, CHARLIE = 1, 2, 3
BUY, SELL = Side.BUY, Side.SELL
COL_TIME, COL_TYPE, COL_ORDER_ID, COL_SIZE, COL_PRICE, COL_DIR = range(6)


def last_event(ex):
    row = ex.msg_rec.to_array()[-1]
    return (
        LobsterEventType(row[COL_TYPE]),
        int(row[COL_ORDER_ID]),
        int(row[COL_SIZE]),
        int(row[COL_PRICE]),
        int(row[COL_DIR]),
    )


def limit(agent, side, price, size, **kwargs):
    return LimitOrderMsg(agent, 0, side, price, size, **kwargs)


def market(agent, side, size):
    return MarketOrderMsg(agent, 0, side, size)


def send(ex, msg):
    ex.kernel.send_message.reset_mock()
    ex.on_message(NOW, msg)
    return [call.args[1:] for call in ex.kernel.send_message.call_args_list]


def msgs(out):
    return [msg for _, msg in out]


def fills(out):
    return [
        (agent, m.order_id, m.price, m.size, m.liquidity)
        for agent, m in out
        if isinstance(m, FillMsg)
    ]


def book(ex):
    """L2 book as ([(price_ticks, lots)], [(price_ticks, lots)]) via the read-only view"""
    view = ex.book_view()
    return (
        [(lvl.price_ticks, lvl.lots) for lvl in view.bids()],
        [(lvl.price_ticks, lvl.lots) for lvl in view.asks()],
    )


class TestPriority:
    def test_better_price_matches_first(self, exchange):
        send(exchange, limit(ALICE, SELL, 101, 5))
        send(exchange, limit(BOB, SELL, 100, 5))

        out = send(exchange, market(CHARLIE, BUY, 5))
        assert fills(out) == [
            (BOB, 2, 100, 5, "maker"),
            (CHARLIE, 3, 100, 5, "taker"),
        ]
        assert book(exchange) == ([], [(101, 5)])

    def test_fifo_within_price_level(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 3))
        send(exchange, limit(BOB, SELL, 100, 3))

        out = send(exchange, market(CHARLIE, BUY, 4))
        assert fills(out) == [
            (ALICE, 1, 100, 3, "maker"),
            (CHARLIE, 3, 100, 3, "taker"),
            (BOB, 2, 100, 1, "maker"),
            (CHARLIE, 3, 100, 1, "taker"),
        ]
        assert 1 not in exchange.orders_by_id
        assert exchange.orders_by_id[2].size == 2
        assert book(exchange) == ([], [(100, 2)])

    def test_partially_filled_order_keeps_queue_position(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 5))
        send(exchange, limit(BOB, SELL, 100, 5))

        # Partially fill ALICE (3 lots left)
        send(exchange, market(CHARLIE, BUY, 2))

        out = send(exchange, market(CHARLIE, BUY, 4))
        assert fills(out) == [
            (ALICE, 1, 100, 3, "maker"),
            (CHARLIE, 4, 100, 3, "taker"),
            (BOB, 2, 100, 1, "maker"),
            (CHARLIE, 4, 100, 1, "taker"),
        ]


class TestPartialFills:
    def test_partial_fill_leaves_remainder_resting(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 10))
        out = send(exchange, market(BOB, BUY, 4))

        assert fills(out) == [
            (ALICE, 1, 100, 4, "maker"),
            (BOB, 2, 100, 4, "taker"),
        ]
        assert [m for m in msgs(out) if isinstance(m, DoneMsg)] == [
            DoneMsg(2, "filled")
        ]
        assert exchange.orders_by_id[1].size == 6
        assert book(exchange) == ([], [(100, 6)])

        assert last_event(exchange) == (
            LobsterEventType.EXECUTION_VISIBLE,
            1,
            4,
            1_000_000,
            -1,
        )

        out = send(exchange, market(BOB, BUY, 6))
        assert [m for m in msgs(out) if isinstance(m, DoneMsg)] == [
            DoneMsg(1, "filled"),
            DoneMsg(3, "filled"),
        ]
        assert book(exchange) == ([], [])
        assert exchange.orders_by_id == {}


class TestPriceLevels:
    def test_market_buy_walks_asks_upward(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 3))
        send(exchange, limit(ALICE, SELL, 101, 3))
        send(exchange, limit(ALICE, SELL, 102, 3))

        out = send(exchange, market(BOB, BUY, 7))
        assert fills(out) == [
            (ALICE, 1, 100, 3, "maker"),
            (BOB, 4, 100, 3, "taker"),
            (ALICE, 2, 101, 3, "maker"),
            (BOB, 4, 101, 3, "taker"),
            (ALICE, 3, 102, 1, "maker"),
            (BOB, 4, 102, 1, "taker"),
        ]
        assert book(exchange) == ([], [(102, 2)])

    def test_market_sell_walks_bids_downward(self, exchange):
        send(exchange, limit(ALICE, BUY, 99, 3))
        send(exchange, limit(BOB, BUY, 100, 3))

        out = send(exchange, market(CHARLIE, SELL, 4))
        assert fills(out) == [
            (BOB, 2, 100, 3, "maker"),
            (CHARLIE, 3, 100, 3, "taker"),
            (ALICE, 1, 99, 1, "maker"),
            (CHARLIE, 3, 99, 1, "taker"),
        ]
        assert book(exchange) == ([(99, 2)], [])


class TestMarketableLimits:
    def test_marketable_limit_fills_at_resting_prices(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 5))
        send(exchange, limit(ALICE, SELL, 101, 5))

        out = send(exchange, limit(BOB, BUY, 101, 8))
        assert fills(out) == [
            (ALICE, 1, 100, 5, "maker"),
            (BOB, 3, 100, 5, "taker"),
            (ALICE, 2, 101, 3, "maker"),
            (BOB, 3, 101, 3, "taker"),
        ]
        assert DoneMsg(3, "filled") in msgs(out)
        assert 3 not in exchange.orders_by_id
        assert book(exchange) == ([], [(101, 2)])

    def test_marketable_limit_remainder_rests_at_limit_price(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 4))
        out = send(exchange, limit(BOB, BUY, 100, 10))

        assert fills(out) == [
            (ALICE, 1, 100, 4, "maker"),
            (BOB, 2, 100, 4, "taker"),
        ]
        assert not any(isinstance(m, DoneMsg) and m.order_id == 2 for m in msgs(out))
        assert exchange.orders_by_id[2].size == 6
        assert book(exchange) == ([(100, 6)], [])

        assert last_event(exchange) == (
            LobsterEventType.SUBMISSION,
            2,
            6,
            1_000_000,
            1,
        )

    def test_marketable_limit_stops_at_its_limit_price(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 5))
        send(exchange, limit(ALICE, SELL, 102, 5))

        out = send(exchange, limit(BOB, BUY, 101, 10))
        assert fills(out) == [
            (ALICE, 1, 100, 5, "maker"),
            (BOB, 3, 100, 5, "taker"),
        ]
        assert book(exchange) == ([(101, 5)], [(102, 5)])

    def test_marketable_limit_sell_side(self, exchange):
        send(exchange, limit(ALICE, BUY, 100, 5))
        out = send(exchange, limit(BOB, SELL, 100, 3))

        assert fills(out) == [
            (ALICE, 1, 100, 3, "maker"),
            (BOB, 2, 100, 3, "taker"),
        ]
        assert book(exchange) == ([(100, 2)], [])

    def test_limit_one_tick_away_does_not_cross(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 5))
        out = send(exchange, limit(BOB, BUY, 99, 5))

        assert fills(out) == []
        assert book(exchange) == ([(99, 5)], [(100, 5)])


class TestCancellations:
    def test_cancel_resting_order(self, exchange):
        send(exchange, limit(ALICE, BUY, 100, 5))
        assert send(exchange, CancelOrderMsg(ALICE, 1)) == [
            (ALICE, DoneMsg(1, "canceled"))
        ]
        assert book(exchange) == ([], [])
        assert exchange.orders_by_id == {}

        assert last_event(exchange)[:3] == (
            LobsterEventType.DELETION,
            1,
            5,
        )

        # Duplicate cancel rejected
        out = send(exchange, CancelOrderMsg(ALICE, 1))
        assert isinstance(out[0][1], OrderRejectedMsg)

        # Ensure no ghost prices remain
        out = send(exchange, market(BOB, SELL, 1))
        assert fills(out) == []
        assert DoneMsg(2, "no_liquidity") in msgs(out)

    def test_cancel_preserves_queue_for_remaining_orders(self, exchange):
        send(exchange, limit(ALICE, BUY, 100, 3))
        send(exchange, limit(BOB, BUY, 100, 4))
        send(exchange, CancelOrderMsg(ALICE, 1))

        assert book(exchange) == ([(100, 4)], [])

        out = send(exchange, market(CHARLIE, SELL, 4))
        assert fills(out) == [
            (BOB, 2, 100, 4, "maker"),
            (CHARLIE, 3, 100, 4, "taker"),
        ]

    def test_cancel_partially_filled_order(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 10))
        send(exchange, market(BOB, BUY, 4))

        assert send(exchange, CancelOrderMsg(ALICE, 1)) == [
            (ALICE, DoneMsg(1, "canceled"))
        ]
        ev_type, _, size, _, _ = last_event(exchange)
        assert ev_type == LobsterEventType.DELETION
        assert size == 6
        assert book(exchange) == ([], [])

    def test_cancel_rejected_for_invalid_order_states(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 5))
        send(exchange, market(BOB, BUY, 5))
        send(exchange, limit(ALICE, BUY, 90, 5))

        test_cases = [
            (ALICE, 99),  # Non-existent
            (BOB, 3),  # Other trader's order
            (ALICE, 1),  # Already filled
        ]
        for agent, order_id in test_cases:
            out = send(exchange, CancelOrderMsg(agent, order_id))
            assert len(out) == 1
            assert out[0][0] == agent
            assert isinstance(out[0][1], OrderRejectedMsg)
            assert out[0][1].reason == "order not found"

        assert book(exchange) == ([(90, 5)], [])


class TestGridAndValidation:
    @pytest.mark.parametrize(
        "price,size",
        [(100.5, 5), (100, 2.5), (0, 5), (-1, 5), (100, 0), (100, -1)],
    )
    def test_invalid_price_or_size_rejected_cleanly(self, exchange, price, size):
        out = send(exchange, limit(ALICE, BUY, price, size))
        assert out == [(ALICE, OrderRejectedMsg(0, "invalid price/size increment"))]
        assert book(exchange) == ([], [])
        assert exchange.orders_by_id == {}
        assert len(exchange.msg_rec) == 0

        # Failed order should not consume sequence IDs
        assert send(exchange, limit(ALICE, BUY, 100, 5))[0] == (
            ALICE,
            OrderAcceptedMsg(0, 1),
        )

    def test_fractional_tick_and_lot_grid(self):
        ex = Exchange(0, MagicMock(), tick_size=0.01, lot_size=0.001)

        accepted = send(ex, limit(ALICE, BUY, 100.01, 0.001))[0][1]
        assert isinstance(accepted, OrderAcceptedMsg)

        for price, size in [(100.005, 0.001), (100.01, 0.0005)]:
            rejected = send(ex, limit(ALICE, BUY, price, size))[0][1]
            assert isinstance(rejected, OrderRejectedMsg)

        assert book(ex) == ([(10001, 1)], [])
        assert ex.msg_rec.to_array()[-1, COL_PRICE] == 10001 * 100

    def test_tick_size_must_fit_lobster_fixed_point(self):
        with pytest.raises(ValueError):
            Exchange(0, MagicMock(), tick_size=1e-5)


class TestEmptyBookAndBookView:
    @pytest.mark.parametrize("side", [BUY, SELL])
    def test_market_order_on_empty_book(self, exchange, side):
        out = send(exchange, market(ALICE, side, 5))
        assert out == [
            (ALICE, OrderAcceptedMsg(0, 1)),
            (ALICE, DoneMsg(1, "no_liquidity")),
        ]
        assert book(exchange) == ([], [])
        assert len(exchange.msg_rec) == 0

    def test_market_order_exceeding_liquidity_does_not_rest(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 3))
        out = send(exchange, market(BOB, BUY, 5))

        assert fills(out) == [(ALICE, 1, 100, 3, "maker"), (BOB, 2, 100, 3, "taker")]
        assert DoneMsg(2, "no_liquidity") in msgs(out)
        assert book(exchange) == ([], [])

    def test_empty_book_view(self, exchange):
        view = exchange.book_view()
        assert view.bids() == () and view.asks() == ()
        assert view.best_bid() is None and view.best_ask() is None

        out = send(exchange, limit(ALICE, BUY, 100, 5, post_only=True))
        assert out == [(ALICE, OrderAcceptedMsg(0, 1))]
        assert book(exchange) == ([(100, 5)], [])

    def test_book_view_aggregation_and_depth_limit(self, exchange):
        for p in (99, 101, 100):
            send(exchange, limit(ALICE, BUY, p, 1))
        send(exchange, limit(CHARLIE, BUY, 101, 2))

        for p in (104, 102, 103):
            send(exchange, limit(BOB, SELL, p, 2))

        view = exchange.book_view()
        assert [(lvl.price_ticks, lvl.lots) for lvl in view.bids(2)] == [
            (101, 3),
            (100, 1),
        ]
        assert [(lvl.price_ticks, lvl.lots) for lvl in view.asks(2)] == [
            (102, 2),
            (103, 2),
        ]

    def test_book_view_reads_send_no_messages(self, exchange):
        send(exchange, limit(ALICE, BUY, 100, 5))
        send(exchange, limit(BOB, SELL, 101, 5))

        exchange.kernel.send_message.reset_mock()
        view = exchange.book_view()
        view.best_bid(), view.best_ask(), view.mid(), view.bids(), view.asks()
        assert not exchange.kernel.send_message.called


class TestPostOnly:
    @pytest.mark.parametrize(
        "side,price,crosses",
        [
            (BUY, 101, True),
            (BUY, 102, True),
            (BUY, 100, False),
            (SELL, 99, True),
            (SELL, 98, True),
            (SELL, 100, False),
        ],
    )
    def test_post_only_order_crossing_logic(self, exchange, side, price, crosses):
        send(exchange, limit(ALICE, BUY, 99, 5))
        send(exchange, limit(ALICE, SELL, 101, 5))
        tape_len = len(exchange.msg_rec)

        out = send(exchange, limit(BOB, side, price, 5, post_only=True))
        if crosses:
            assert out == [
                (BOB, OrderRejectedMsg(0, "post_only order would cross the book"))
            ]
            assert len(exchange.msg_rec) == tape_len
            assert 3 not in exchange.orders_by_id
            assert book(exchange) == ([(99, 5)], [(101, 5)])
        else:
            assert out == [(BOB, OrderAcceptedMsg(0, 3))]
            assert exchange.orders_by_id[3].price == price


class TestSelfTradePrevention:
    def test_self_trade_full_removes_resting_order(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 5))
        out = send(exchange, limit(ALICE, BUY, 100, 5))

        assert fills(out) == []
        assert DoneMsg(1, "self-trade") in msgs(out)
        assert book(exchange) == ([], [])
        assert event_types(exchange) == [
            LobsterEventType.SUBMISSION,
            LobsterEventType.DELETION,
        ]

    def test_self_trade_partial_reduces_resting_order(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 5))
        out = send(exchange, market(ALICE, BUY, 3))

        assert fills(out) == []
        assert not any(isinstance(m, DoneMsg) and m.order_id == 1 for m in msgs(out))
        assert exchange.orders_by_id[1].size == 2
        assert book(exchange) == ([], [(100, 2)])
        assert last_event(exchange)[0] == LobsterEventType.PARTIAL_CANCEL

    def test_self_trade_then_trades_with_queue_behind(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 2))
        send(exchange, limit(BOB, SELL, 100, 3))

        # ALICE crosses 4: 2 cancels against self, remaining 2 fills against BOB
        out = send(exchange, market(ALICE, BUY, 4))

        assert fills(out) == [
            (BOB, 2, 100, 2, "maker"),
            (ALICE, 3, 100, 2, "taker"),
        ]
        assert DoneMsg(1, "self-trade") in msgs(out)
        assert book(exchange) == ([], [(100, 1)])

    def test_self_trade_remainder_rests(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 2))
        out = send(exchange, limit(ALICE, BUY, 100, 5))

        assert fills(out) == []
        assert book(exchange) == ([(100, 3)], [])
        assert exchange.orders_by_id[2].size == 3


EMPTY_ASK, EMPTY_BID = 9_999_999_999, -9_999_999_999
SCALE = 10_000  # tick_size=1.0 -> price * 10000


def make_exchange(**kwargs):
    return Exchange(0, MagicMock(), tick_size=1.0, lot_size=1.0, **kwargs)


def lobster_row(asks=(), bids=(), levels=10, scale=SCALE):
    """expected LOBSTER row: AskP1, AskS1, BidP1, BidS1, AskP2, ..."""
    row = [0] * (4 * levels)
    row[0::4] = [EMPTY_ASK] * levels
    row[2::4] = [EMPTY_BID] * levels
    for i, (p, s) in enumerate(asks):
        row[4 * i], row[4 * i + 1] = p * scale, s
    for i, (p, s) in enumerate(bids):
        row[4 * i + 2], row[4 * i + 3] = p * scale, s
    return row


def rows(ex):
    return ex.book_rec.to_array().tolist()


def event_types(ex):
    if len(ex.msg_rec) == 0:
        return []
    return [LobsterEventType(t) for t in ex.msg_rec.to_array()[:, COL_TYPE]]


def run_scenario(ex):
    """mixed flow: resting orders, sweep, cancel, STP, marketable limit"""
    send(ex, limit(ALICE, SELL, 100, 3))
    send(ex, limit(BOB, SELL, 101, 3))
    send(ex, limit(ALICE, BUY, 98, 4))
    send(ex, market(CHARLIE, BUY, 4))  # sweeps 100, partially 101
    send(ex, CancelOrderMsg(ALICE, 3))
    send(ex, limit(BOB, BUY, 99, 2))
    send(ex, market(BOB, SELL, 1))  # STP against own bid
    send(ex, limit(CHARLIE, BUY, 101, 5))  # marketable, remainder rests
    ex.kernel_stop(NOW)


class TestTapeRecording:
    def test_msg_and_book_rec_row_alignment(self):
        ex = make_exchange()
        run_scenario(ex)

        assert len(ex.msg_rec) > 0
        assert len(ex.msg_rec) == len(ex.book_rec)
        assert ex.msg_rec.to_array().shape == (len(ex.book_rec), 6)
        assert ex.msg_rec.to_array().dtype == np.int64

    def test_no_rows_without_events(self, exchange):
        send(exchange, market(ALICE, BUY, 5))
        send(exchange, limit(ALICE, BUY, 100.5, 5))
        send(exchange, CancelOrderMsg(ALICE, 99))

        assert len(exchange.msg_rec) == 0
        assert len(exchange.book_rec) == 0
        assert exchange.msg_rec.to_array().shape == (0, 6)

    def test_rows_match_book_view_after_every_message(self):
        ex = make_exchange()
        script = [
            limit(ALICE, SELL, 100, 3),
            limit(BOB, SELL, 101, 3),
            limit(ALICE, BUY, 98, 4),
            market(CHARLIE, BUY, 4),
            limit(BOB, BUY, 99, 2),
            market(BOB, SELL, 1),
            limit(CHARLIE, BUY, 101, 5),
            CancelOrderMsg(CHARLIE, 8),
        ]
        for msg in script:
            n_before = len(ex.msg_rec)
            send(ex, msg)
            if len(ex.msg_rec) == n_before:
                continue
            bids, asks = book(ex)
            assert rows(ex)[-1] == lobster_row(asks=asks, bids=bids), msg


@pytest.fixture
def chunk_files_at_cleanup(monkeypatch):
    """kernel_stop deletes the npy chunks after merging them into CSV,
    so record how many chunk files each recorder had right before cleanup."""
    seen = {}
    orig = RowRecorder.cleanup_chunks

    def spy(self):
        seen[self.prefix] = [f.name for f in self._files if f.exists()]
        orig(self)

    monkeypatch.setattr(RowRecorder, "cleanup_chunks", spy)
    return seen


def load_csv(path, n_cols):
    return np.loadtxt(path, delimiter=",", dtype=np.int64, ndmin=2).reshape(-1, n_cols)


class TestSpillEquivalence:
    def test_spill_and_memory_exchanges_agree(self, tmp_path, chunk_files_at_cleanup):
        mem = make_exchange()
        spill = make_exchange(
            spill_dir=tmp_path,
            book_chunk_rows=2,
        )
        run_scenario(mem)
        run_scenario(spill)

        assert len(spill.book_rec) == len(spill.msg_rec) == len(mem.msg_rec)

        # the run was really chunked on disk before kernel_stop merged it
        assert len(chunk_files_at_cleanup["orderbook"]) > 1
        assert len(chunk_files_at_cleanup["message"]) > 1

        # kernel_stop leaves only the CSV tapes behind
        assert list(tmp_path.glob("*.npy")) == []
        msg = load_csv(tmp_path / "message.csv", 6)
        book = load_csv(tmp_path / "orderbook.csv", mem.book_rec.n_cols)
        assert (msg == mem.msg_rec.to_array()).all()
        assert (book == mem.book_rec.to_array()).all()

    def test_kernel_stop_flushes_tail_to_disk(self, tmp_path, chunk_files_at_cleanup):
        ex = make_exchange(
            spill_dir=tmp_path,
            book_chunk_rows=1000,
        )
        send(ex, limit(ALICE, BUY, 100, 5))
        # chunk not full yet -> nothing spilled
        assert list(tmp_path.glob("*.npy")) == []

        ex.kernel_stop(NOW)

        # the partial tail was flushed as exactly one chunk, then merged + cleaned
        assert chunk_files_at_cleanup["message"] == ["message_000000.npy"]
        assert list(tmp_path.glob("*.npy")) == []

        # [time, event_type, order_id, size, price, direction]
        msg = load_csv(tmp_path / "message.csv", 6)
        assert msg.shape == (1, 6)
        assert msg[0, 1:].tolist() == [
            LobsterEventType.SUBMISSION.value,
            1,
            5,
            100 * SCALE,
            1,
        ]
