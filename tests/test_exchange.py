import datetime as dt
from unittest.mock import MagicMock

import numpy as np
import pytest

from exchange import (
    BookSnapshotMsg,
    BookSnapshotRequestMsg,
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
    snap = ex.get_snapshot()
    return snap.bids, snap.asks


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

        event = exchange.tape[-1]
        assert (
            event.event_type,
            event.order_id,
            event.size,
            event.price,
            event.direction,
        ) == (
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

        event = exchange.tape[-1]
        assert (
            event.event_type,
            event.order_id,
            event.size,
            event.price,
            event.direction,
        ) == (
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

        event = exchange.tape[-1]
        assert (event.event_type, event.order_id, event.size) == (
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
        assert exchange.tape[-1].event_type == LobsterEventType.DELETION
        assert exchange.tape[-1].size == 6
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
        assert exchange.tape == []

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
        assert ex.tape[-1].price == 10001 * 100

    def test_tick_size_must_fit_lobster_fixed_point(self):
        with pytest.raises(ValueError):
            Exchange(0, MagicMock(), tick_size=1e-5)


class TestEmptyBookAndSnapshots:
    @pytest.mark.parametrize("side", [BUY, SELL])
    def test_market_order_on_empty_book(self, exchange, side):
        out = send(exchange, market(ALICE, side, 5))
        assert out == [
            (ALICE, OrderAcceptedMsg(0, 1)),
            (ALICE, DoneMsg(1, "no_liquidity")),
        ]
        assert book(exchange) == ([], [])
        assert exchange.tape == []

    def test_market_order_exceeding_liquidity_does_not_rest(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 3))
        out = send(exchange, market(BOB, BUY, 5))

        assert fills(out) == [(ALICE, 1, 100, 3, "maker"), (BOB, 2, 100, 3, "taker")]
        assert DoneMsg(2, "no_liquidity") in msgs(out)
        assert book(exchange) == ([], [])

    def test_empty_book_snapshot(self, exchange):
        assert send(exchange, BookSnapshotRequestMsg(ALICE)) == [
            (ALICE, BookSnapshotMsg([], []))
        ]

        out = send(exchange, limit(ALICE, BUY, 100, 5, post_only=True))
        assert out == [(ALICE, OrderAcceptedMsg(0, 1))]
        assert book(exchange) == ([(100, 5)], [])

    def test_snapshot_aggregation_and_depth_limit(self, exchange):
        for p in (99, 101, 100):
            send(exchange, limit(ALICE, BUY, p, 1))
        send(exchange, limit(CHARLIE, BUY, 101, 2))

        for p in (104, 102, 103):
            send(exchange, limit(BOB, SELL, p, 2))

        snap = send(exchange, BookSnapshotRequestMsg(CHARLIE, depth=2))[0][1]
        assert snap.bids == [(101, 3), (100, 1)]
        assert snap.asks == [(102, 2), (103, 2)]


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
        tape_len = len(exchange.tape)

        out = send(exchange, limit(BOB, side, price, 5, post_only=True))
        if crosses:
            assert out == [
                (BOB, OrderRejectedMsg(0, "post_only order would cross the book"))
            ]
            assert len(exchange.tape) == tape_len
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
        assert [e.event_type for e in exchange.tape] == [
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
        assert exchange.tape[-1].event_type == LobsterEventType.PARTIAL_CANCEL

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
    return [e.event_type for e in ex.tape]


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


class TestBookRecording:
    def test_one_row_per_tape_event(self):
        ex = make_exchange()
        run_scenario(ex)

        assert len(ex.tape) > 0
        assert len(ex.book_rec) == len(ex.tape)
        assert ex.book_rec.to_array().shape == (len(ex.tape), 40)
        assert ex.book_rec.to_array().dtype == np.int64

    def test_no_rows_without_tape_events(self, exchange):
        send(exchange, market(ALICE, BUY, 5))  # empty book: no_liquidity
        send(exchange, limit(ALICE, BUY, 100.5, 5))  # rejected
        send(exchange, CancelOrderMsg(ALICE, 99))  # rejected

        assert exchange.tape == []
        assert len(exchange.book_rec) == 0
        assert exchange.book_rec.to_array().shape == (0, 40)

    def test_submission_row_and_column_layout(self, exchange):
        send(exchange, limit(ALICE, BUY, 100, 5))
        assert rows(exchange) == [lobster_row(bids=[(100, 5)])]

        # explicit positions: AskP1, AskS1, BidP1, BidS1, AskP2, AskS2, ...
        send(exchange, limit(BOB, SELL, 102, 7))
        send(exchange, limit(BOB, SELL, 103, 8))
        send(exchange, limit(ALICE, BUY, 99, 6))
        last = exchange.book_rec.to_array()[-1]
        assert last[0:8].tolist() == [
            102 * SCALE, 7, 100 * SCALE, 5,
            103 * SCALE, 8, 99 * SCALE, 6,
        ]  # fmt: skip
        assert last[8::4].tolist() == [EMPTY_ASK] * 8
        assert last[10::4].tolist() == [EMPTY_BID] * 8
        assert last[9::2].tolist() == [0] * 16  # sizes of empty levels

    def test_aggregates_orders_at_same_level(self, exchange):
        send(exchange, limit(ALICE, BUY, 100, 3))
        send(exchange, limit(BOB, BUY, 100, 4))
        assert rows(exchange)[-1] == lobster_row(bids=[(100, 7)])

    def test_row_after_each_execution_clears_emptied_level(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 3))
        send(exchange, limit(ALICE, SELL, 101, 3))
        send(exchange, market(BOB, BUY, 4))

        assert event_types(exchange) == [
            LobsterEventType.SUBMISSION,
            LobsterEventType.SUBMISSION,
            LobsterEventType.EXECUTION_VISIBLE,
            LobsterEventType.EXECUTION_VISIBLE,
        ]
        assert rows(exchange) == [
            lobster_row(asks=[(100, 3)]),
            lobster_row(asks=[(100, 3), (101, 3)]),
            # level 100 fully consumed: must be gone, not (100, 0)
            lobster_row(asks=[(101, 3)]),
            lobster_row(asks=[(101, 2)]),
        ]

    def test_partial_execution_row(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 10))
        send(exchange, market(BOB, BUY, 4))
        assert rows(exchange)[-1] == lobster_row(asks=[(100, 6)])

    def test_cancel_row(self, exchange):
        send(exchange, limit(ALICE, BUY, 100, 3))
        send(exchange, limit(BOB, BUY, 100, 4))
        send(exchange, limit(BOB, BUY, 99, 2))
        send(exchange, CancelOrderMsg(ALICE, 1))
        assert rows(exchange)[-1] == lobster_row(bids=[(100, 4), (99, 2)])

        send(exchange, CancelOrderMsg(BOB, 2))
        send(exchange, CancelOrderMsg(BOB, 3))
        assert rows(exchange)[-1] == lobster_row()

    def test_marketable_limit_remainder_rows(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 4))
        send(exchange, limit(BOB, BUY, 100, 10))

        assert event_types(exchange)[1:] == [
            LobsterEventType.EXECUTION_VISIBLE,
            LobsterEventType.SUBMISSION,
        ]
        assert rows(exchange)[1:] == [
            lobster_row(),  # after the execution, before the remainder rests
            lobster_row(bids=[(100, 6)]),
        ]

    def test_self_trade_full_row(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 5))
        send(exchange, limit(ALICE, BUY, 100, 5))

        assert event_types(exchange)[1:] == [LobsterEventType.DELETION]
        assert rows(exchange) == [lobster_row(asks=[(100, 5)]), lobster_row()]

    def test_self_trade_partial_row(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 5))
        send(exchange, market(ALICE, BUY, 3))

        assert event_types(exchange)[1:] == [LobsterEventType.PARTIAL_CANCEL]
        assert rows(exchange)[-1] == lobster_row(asks=[(100, 2)])

    def test_self_trade_then_trade_with_queue_behind(self, exchange):
        send(exchange, limit(ALICE, SELL, 100, 2))
        send(exchange, limit(BOB, SELL, 100, 3))
        send(exchange, market(ALICE, BUY, 4))

        assert event_types(exchange)[2:] == [
            LobsterEventType.DELETION,
            LobsterEventType.EXECUTION_VISIBLE,
        ]
        assert rows(exchange) == [
            lobster_row(asks=[(100, 2)]),
            lobster_row(asks=[(100, 5)]),
            lobster_row(asks=[(100, 3)]),
            lobster_row(asks=[(100, 1)]),
        ]

    def test_rows_match_get_snapshot_after_every_message(self):
        """independent cross-check: row k == get_snapshot() right after event k"""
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
            n_before = len(ex.tape)
            send(ex, msg)
            if len(ex.tape) == n_before:
                continue
            snap = ex.get_snapshot()
            assert rows(ex)[-1] == lobster_row(asks=snap.asks, bids=snap.bids), msg

    def test_depth_truncation_and_row_width(self):
        ex = make_exchange(book_levels=2)
        for p in (97, 99, 98):
            send(ex, limit(ALICE, BUY, p, 1))
        for p in (104, 102, 103):
            send(ex, limit(BOB, SELL, p, 2))

        assert ex.book_rec.to_array().shape == (6, 8)
        assert rows(ex)[-1] == lobster_row(
            asks=[(102, 2), (103, 2)], bids=[(99, 1), (98, 1)], levels=2
        )

    def test_price_scaling_on_fractional_grid(self):
        ex = Exchange(0, MagicMock(), tick_size=0.01, lot_size=0.001)
        send(ex, limit(ALICE, BUY, 100.01, 0.001))

        row = ex.book_rec.to_array()[0]
        assert row[2] == 10001 * 100  # 100.01 * 10000
        assert row[3] == 1  # size in lots
        assert row[2] == ex.tape[-1].price  # same fixed-point as the message file

    @pytest.mark.parametrize("levels", [None, 0])
    def test_recording_can_be_disabled(self, levels):
        ex = make_exchange(book_levels=levels)
        run_scenario(ex)
        assert ex.book_rec is None
        assert len(ex.tape) > 0

    def test_default_depth_is_ten(self):
        ex = make_exchange()
        assert ex.book_levels == 10
        assert ex.book_rec.n_cols == 40

    def test_get_snapshot_and_request_skip_empty_levels(self, exchange):
        """_levels() must not count transient zero-size levels toward depth"""
        send(exchange, limit(ALICE, SELL, 100, 3))
        send(exchange, limit(ALICE, SELL, 101, 3))
        send(exchange, limit(ALICE, SELL, 102, 3))
        send(exchange, market(BOB, BUY, 3))

        snap = send(exchange, BookSnapshotRequestMsg(BOB, depth=2))[0][1]
        assert snap.asks == [(101, 3), (102, 3)]


class TestRowRecorder:
    @staticmethod
    def fill(rec, n):
        for i in range(n):
            rec.new_row()[:] = np.arange(rec.n_cols) + 100 * i

    @staticmethod
    def expected(n, n_cols):
        return np.arange(n_cols)[None, :] + 100 * np.arange(n)[:, None]

    def test_empty(self):
        rec = RowRecorder(4, chunk_rows=3)
        assert len(rec) == 0
        assert rec.to_array().shape == (0, 4)
        assert list(rec.iter_chunks()) == []

    @pytest.mark.parametrize("n", [1, 3, 4, 7, 9])
    def test_in_memory_chunk_rollover(self, n):
        rec = RowRecorder(4, chunk_rows=3)
        self.fill(rec, n)

        assert len(rec) == n
        assert (rec.to_array() == self.expected(n, 4)).all()
        assert sum(len(c) for c in rec.iter_chunks()) == n

    @pytest.mark.parametrize("n", [1, 3, 4, 7, 9])
    def test_spill_roundtrip(self, tmp_path, n):
        rec = RowRecorder(4, chunk_rows=3, spill_dir=tmp_path / "book")
        self.fill(rec, n)
        rec.flush()

        files = sorted((tmp_path / "book").glob("orderbook_*.npy"))
        assert len(files) == -(-n // 3)  # ceil(n / 3)
        assert len(rec) == n
        assert (rec.to_array() == self.expected(n, 4)).all()

    def test_spill_keeps_only_one_chunk_in_memory(self, tmp_path):
        rec = RowRecorder(4, chunk_rows=3, spill_dir=tmp_path)
        self.fill(rec, 10)
        assert rec._chunks == []
        assert rec._buf.shape == (3, 4)

    def test_spill_unflushed_tail_is_still_readable(self, tmp_path):
        rec = RowRecorder(4, chunk_rows=3, spill_dir=tmp_path)
        self.fill(rec, 4)  # 1 file on disk + 1 row in buffer
        assert (rec.to_array() == self.expected(4, 4)).all()

    def test_flush_is_idempotent_and_appendable(self, tmp_path):
        rec = RowRecorder(4, chunk_rows=3, spill_dir=tmp_path)
        self.fill(rec, 2)
        rec.flush()
        rec.flush()
        assert len(list(tmp_path.glob("*.npy"))) == 1
        rec.new_row()[:] = 7
        assert len(rec) == 3
        assert rec.to_array()[-1].tolist() == [7, 7, 7, 7]

    def test_to_csv_headerless_integers(self, tmp_path):
        rec = RowRecorder(4, chunk_rows=3)
        self.fill(rec, 5)
        path = tmp_path / "orderbook.csv"
        rec.to_csv(path)

        lines = path.read_text().splitlines()
        assert len(lines) == 5
        assert lines[0] == "0,1,2,3"
        assert all("." not in ln and "e" not in ln for ln in lines)
        loaded = np.loadtxt(path, delimiter=",", dtype=np.int64, ndmin=2)
        assert (loaded == self.expected(5, 4)).all()

    def test_to_csv_preserves_large_sentinels(self, tmp_path):
        rec = RowRecorder(2)
        rec.new_row()[:] = [EMPTY_ASK, EMPTY_BID]
        path = tmp_path / "x.csv"
        rec.to_csv(path)
        assert path.read_text().strip() == f"{EMPTY_ASK},{EMPTY_BID}"


class TestSpillEquivalence:
    def test_spill_and_memory_exchanges_agree(self, tmp_path):
        mem = make_exchange()
        spill = make_exchange(book_spill_dir=tmp_path / "book", book_chunk_rows=2)
        run_scenario(mem)
        run_scenario(spill)

        assert len(spill.book_rec) == len(spill.tape) == len(mem.tape)
        assert len(list((tmp_path / "book").glob("*.npy"))) > 1
        assert (mem.book_rec.to_array() == spill.book_rec.to_array()).all()

    def test_kernel_stop_flushes_tail_to_disk(self, tmp_path):
        ex = make_exchange(book_spill_dir=tmp_path, book_chunk_rows=1000)
        send(ex, limit(ALICE, BUY, 100, 5))
        assert list(tmp_path.glob("*.npy")) == []  # still buffered

        ex.kernel_stop(NOW)
        files = list(tmp_path.glob("*.npy"))
        assert len(files) == 1
        assert np.load(files[0]).tolist() == [lobster_row(bids=[(100, 5)])]

    def test_csv_export_matches_in_memory_array(self, tmp_path):
        ex = make_exchange(book_chunk_rows=3)
        run_scenario(ex)
        path = tmp_path / "orderbook_10.csv"
        ex.book_rec.to_csv(path)

        loaded = np.loadtxt(path, delimiter=",", dtype=np.int64, ndmin=2)
        assert (loaded == ex.book_rec.to_array()).all()
