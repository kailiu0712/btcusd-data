import dataclasses
import datetime as dt

import numpy as np
import pytest

import exchange as exchange_module
from exchange import (
    BookView,
    CancelOrderMsg,
    Exchange,
    Level,
    LimitOrderMsg,
    MarketOrderMsg,
    Side,
)
from kernel import Kernel

T0 = dt.datetime(2026, 1, 1, 9, 30)
MAKER, TAKER = 1, 2


@pytest.fixture
def env():
    kernel = Kernel(3, default_latency=dt.timedelta(milliseconds=1))
    kernel.now = T0  # exchange._route -> kernel.send_message needs a clock
    ex = Exchange(0, kernel, tick_size=0.01, lot_size=0.0001)
    return kernel, ex, ex.book_view()


def limit(ex, agent, cid, side, price, size):
    ex.on_message(T0, LimitOrderMsg(agent, cid, side, price, size))


def market(ex, agent, cid, side, size):
    ex.on_message(T0, MarketOrderMsg(agent, cid, side, size))


# basic behaviour


def test_view_is_singleton_and_typed(env):
    _, ex, view = env
    assert isinstance(view, BookView)
    assert ex.book_view() is view


def test_empty_book(env):
    _, _, view = env
    assert view.best_bid() is None and view.best_ask() is None
    assert view.best_bid_ticks() is None and view.best_ask_ticks() is None
    assert view.mid() is None and view.spread() is None
    assert view.bids() == () and view.asks() == ()
    assert view.is_empty(Side.BUY) and view.is_empty(Side.SELL)
    assert view.size_at(Side.BUY, 100.0) == 0.0


def test_levels_units_and_ordering(env):
    _, ex, view = env
    limit(ex, MAKER, 1, Side.BUY, 99.95, 1.0)
    limit(ex, MAKER, 2, Side.BUY, 99.94, 2.0)
    limit(ex, MAKER, 3, Side.BUY, 99.95, 0.5)  # same level, aggregated
    limit(ex, MAKER, 4, Side.SELL, 100.05, 1.0)
    limit(ex, MAKER, 5, Side.SELL, 100.07, 3.0)

    assert view.best_bid() == 99.95 and view.best_ask() == 100.05
    assert view.best_bid_ticks() == 9995 and view.best_ask_ticks() == 10005
    assert view.mid() == 100.0
    assert view.spread() == pytest.approx(0.10)

    bids = view.bids()
    assert [l.price for l in bids] == [99.95, 99.94]  # best first
    assert bids[0] == Level(99.95, 1.5, 9995, 15000)
    assert [l.price for l in view.asks()] == [100.05, 100.07]  # best first

    assert len(view.bids(1)) == 1 and view.bids(0) == ()
    assert view.size_at(Side.BUY, 99.95) == pytest.approx(1.5)
    assert view.size_at(Side.SELL, 100.07) == pytest.approx(3.0)
    assert view.size_at(Side.BUY, 50.0) == 0.0
    assert view.size_at(Side.BUY, 99.951) == 0.0  # off-tick


def test_view_is_live(env):
    _, ex, view = env
    limit(ex, MAKER, 1, Side.SELL, 100.05, 1.0)
    limit(ex, MAKER, 2, Side.BUY, 99.95, 1.0)
    assert view.best_ask() == 100.05

    market(ex, TAKER, 10, Side.BUY, 0.4)  # partial fill of the ask
    assert view.size_at(Side.SELL, 100.05) == pytest.approx(0.6)

    market(ex, TAKER, 11, Side.BUY, 0.6)  # clears the level
    assert view.best_ask() is None and view.is_empty(Side.SELL)

    ex.on_message(T0, CancelOrderMsg(MAKER, next(iter(ex.orders_by_id))))
    assert view.best_bid() is None and view.mid() is None


# read-only guarantees


def test_view_has_no_mutating_public_api():
    public = {n for n in dir(BookView) if not n.startswith("_")}
    assert public == {
        "tick_size", "lot_size",
        "best_bid_ticks", "best_ask_ticks", "best_bid", "best_ask",
        "mid", "spread", "bids", "asks", "size_at", "is_empty",
    }  # fmt: skip


def test_view_attributes_cannot_be_set_or_deleted(env):
    _, ex, view = env
    with pytest.raises(AttributeError):
        view.best_bid = lambda: 1.0
    with pytest.raises(AttributeError):
        view.anything = 1
    with pytest.raises(AttributeError):
        view._ex = None
    with pytest.raises(AttributeError):
        del view._ex
    with pytest.raises(AttributeError):
        view.tick_size = 1.0  # property without setter
    assert ex.tick_size == 0.01


def test_returned_values_are_immutable(env):
    _, ex, view = env
    limit(ex, MAKER, 1, Side.BUY, 99.95, 1.0)
    bids = view.bids()
    assert isinstance(bids, tuple)
    assert dataclasses.is_dataclass(bids[0])
    with pytest.raises(dataclasses.FrozenInstanceError):
        bids[0].size = 999.0
    with pytest.raises(TypeError):
        bids[0] = None  # type: ignore[index]


def test_returned_levels_do_not_alias_internal_state(env):
    _, ex, view = env
    limit(ex, MAKER, 1, Side.BUY, 99.95, 1.0)
    before = view.bids()
    market(ex, TAKER, 10, Side.SELL, 0.5)
    # an earlier read is a frozen copy, not a window into the live level
    assert before[0].size == pytest.approx(1.0)
    assert view.bids()[0].size == pytest.approx(0.5)


def _book_state(ex):
    return (
        {p: (lv.total_size, list(lv.orders)) for p, lv in ex.bids.items()},
        {p: (lv.total_size, list(lv.orders)) for p, lv in ex.asks.items()},
        dict(ex.orders_by_id),
    )


def test_reads_have_no_side_effects(env):
    kernel, ex, view = env
    limit(ex, MAKER, 1, Side.BUY, 99.95, 1.0)
    limit(ex, MAKER, 2, Side.SELL, 100.05, 1.0)
    market(ex, TAKER, 10, Side.BUY, 1.0)  # leaves a stale heap entry behind

    state = _book_state(ex)
    msg_rows, book_rows = len(ex.msg_rec), len(ex.book_rec)
    book_arr = ex.book_rec.to_array().copy()
    order_seq, trade_seq = repr(ex._order_seq), repr(ex._trade_seq)
    queued = len(kernel._queue)

    for _ in range(3):
        view.best_bid(), view.best_ask(), view.best_bid_ticks(), view.best_ask_ticks()
        view.mid(), view.spread(), view.bids(5), view.asks(5)
        view.size_at(Side.BUY, 99.95), view.is_empty(Side.SELL)

    assert _book_state(ex) == state
    assert (len(ex.msg_rec), len(ex.book_rec)) == (msg_rows, book_rows)
    assert np.array_equal(ex.book_rec.to_array(), book_arr)
    assert (repr(ex._order_seq), repr(ex._trade_seq)) == (order_seq, trade_seq)
    assert len(kernel._queue) == queued  # no messages sent by reads


def test_snapshot_messages_are_gone():
    for name in ("BookSnapshotMsg", "BookSnapshotRequestMsg"):
        assert not hasattr(exchange_module, name)
    assert not hasattr(Exchange, "get_snapshot")
    assert not hasattr(Exchange, "_handle_snapshot_request")
