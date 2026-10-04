"""Drive the real ``Exchange`` with a historical Kraken L3 stream.

Two modes
---------
mirror (default)
    Every book event becomes an exchange message:
        add     -> LimitOrderMsg(post_only=True)
        modify  -> CancelOrderMsg + LimitOrderMsg   (the exchange has no amend;
                   this loses queue position, which is measured, not hidden)
        delete  -> CancelOrderMsg
    Trades are *not* submitted, because the maker-side modify/delete events
    in the book channel already carry their effect.  Each historical trade
    is instead checked against the exchange's best opposite quote at that
    moment (trade-at-best agreement).

taker
    Like mirror, but each historical trade group (same microsecond, same
    taker side) is turned into one MarketOrderMsg of the group's total
    quantity, submitted by a separate "taker" agent.  The maker-side book
    events that Kraken published for that fill are skipped, so the
    matching engine - not the data - decides which resting orders fill and
    at what price.  The exchange's fills are then compared with Kraken's
    trades (price, quantity, maker order identity).

Both modes re-synchronise at every snapshot block: the drift accumulated
since the previous snapshot is measured, then both books are rebuilt from
the snapshot.

Why post_only on adds
---------------------
In the feed an 'add' is an order that *rested*.  If it would cross our
book, our book is wrong, not the order.  Rejecting it (and counting the
rejection) keeps the exchange from inventing a trade that never happened.
"""

from __future__ import annotations

import datetime as dt
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from exchange import (
    CancelOrderMsg,
    DoneMsg,
    Exchange,
    FillMsg,
    LimitOrderMsg,
    MarketOrderMsg,
    OrderAcceptedMsg,
    OrderRejectedMsg,
    Side,
)
from .kraken_l3 import ADD, DELETE, MODIFY, SNAPSHOT, TRADE, DayTable
from .refbook import RefBook

EXCHANGE_ID = 0
MAKER_ID = 1  # every historical resting order
TAKER_ID = 2  # synthetic market orders in taker mode

_EPOCH = dt.datetime(1970, 1, 1)
STALE_NS = 2_000_000_000  # a trade more than 2 s after the last book event sits in a feed gap
DEPTH = 10  # price levels per side compared against the reference / snapshot


def ns_to_dt(ns: int) -> dt.datetime:
    return _EPOCH + dt.timedelta(microseconds=int(ns) // 1000)


class CaptureKernel:
    """Stand-in for ``Kernel``: records every message the exchange routes.

    The exchange only calls ``send_message``; replay reads the outbox after
    each message to learn what the exchange decided.
    """

    def __init__(self) -> None:
        self.outbox: list[tuple[int, object]] = []

    def send_message(self, sender: int, recipient: int, msg, delay=None) -> None:
        self.outbox.append((recipient, msg))

    def drain(self) -> list[tuple[int, object]]:
        out = self.outbox
        self.outbox = []
        return out


@dataclass(slots=True)
class TradeGroup:
    """Historical trades that share one microsecond and one taker side."""

    us: int  # microsecond of the first trade
    side: int  # taker side
    rows: list[int]  # row indices of the trade rows
    prices: list[float]
    qtys: list[float]
    maker_rows: list[int] = field(default_factory=list)  # book rows explained by this group
    exec_row: int = -1  # earliest of trade rows and maker rows: where we execute


class ExchangeMirror:
    """Keeps an ``Exchange`` in step with Kraken order ids."""

    def __init__(self, tick: float, lot: float):
        self.tick, self.lot = tick, lot
        self.k2x: dict[str, int] = {}  # kraken id -> exchange order id
        self.x2k: dict[int, str] = {}
        self.counts: Counter = Counter()
        self._cid = 0
        self._new_exchange()

    def _new_exchange(self) -> None:
        # book_levels=None: no LOBSTER orderbook rows, the reference book already covers it
        self.kernel = CaptureKernel()
        self.ex = Exchange(EXCHANGE_ID, self.kernel, tick_size=self.tick, lot_size=self.lot, book_levels=None)

    # ---- helpers ------------------------------------------------------
    def _next_cid(self) -> int:
        self._cid += 1
        return self._cid

    def _price_ok(self, price: float) -> float:
        # Build the float exactly the way Exchange._price_to_ticks rebuilds it
        # (ticks * tick_size), so its increment check is an exact 0 - otherwise a
        # size like 24445.203166 at lot 1e-8 fails the 1e-14 absolute tolerance.
        return round(price / self.tick) * self.tick

    def _qty_ok(self, qty: float) -> float:
        return round(qty / self.lot) * self.lot

    def _submit_limit(self, kid: str, side: int, price: float, qty: float, now: dt.datetime,
                      post_only: bool = True) -> None:
        cid = self._next_cid()
        msg = LimitOrderMsg(MAKER_ID, cid, Side.BUY if side > 0 else Side.SELL,
                            self._price_ok(price), self._qty_ok(qty), post_only=post_only)
        self.ex.on_message(now, msg)
        for _, reply in self.kernel.drain():
            if isinstance(reply, OrderRejectedMsg) and reply.client_order_id == cid:
                self.counts["rejected_cross" if "cross" in reply.reason else "rejected_increment"] += 1
                return
            if isinstance(reply, OrderAcceptedMsg) and reply.client_order_id == cid:
                self.k2x[kid] = reply.order_id
                self.x2k[reply.order_id] = kid
            if isinstance(reply, FillMsg):
                self.counts["unexpected_fill"] += 1  # only possible for non-post-only orders
            if isinstance(reply, DoneMsg) and reply.reason == "filled":
                self._forget(kid)

    def _cancel(self, kid: str, now: dt.datetime) -> None:
        xid = self.k2x.get(kid)
        if xid is None:
            return
        self.ex.on_message(now, CancelOrderMsg(MAKER_ID, xid))
        self.kernel.drain()
        self._forget(kid)

    def _forget(self, kid: str) -> None:
        xid = self.k2x.pop(kid, None)
        if xid is not None:
            self.x2k.pop(xid, None)

    # ---- event application --------------------------------------------
    def reset(self, rows: list[tuple[str, int, float, float, int]]) -> None:
        """Rebuild the exchange from a snapshot block, oldest order first (FIFO)."""
        self._new_exchange()
        self.k2x.clear()
        self.x2k.clear()
        for oid, side, price, qty, t in sorted(rows, key=lambda r: r[4]):
            self._submit_limit(oid, side, price, qty, ns_to_dt(t), post_only=False)

    def add(self, kid: str, side: int, price: float, qty: float, now: dt.datetime,
            placed: Optional[dt.datetime] = None) -> None:
        """``placed`` is the order's own timestamp (event_timestamp).  An order
        that re-enters the 100-level window is published as 'add' long after
        it was placed, but at Kraken it sits *ahead* of everything younger at
        its price.  The exchange has no insert-at-position, so younger orders
        at that price are cancelled and re-submitted behind it (counted as
        ``requeued_for_priority``)."""
        if kid in self.k2x:
            self.counts["add_replace"] += 1
            self._cancel(kid, now)
        self.counts["add"] += 1
        placed = placed or now
        younger = []
        level = (self.ex.bids if side > 0 else self.ex.asks).get(round(price / self.tick))
        if level is not None:
            younger = [(self.x2k.get(o.order_id), o.time, o.size * self.lot) for o in level.orders.values()
                       if o.time > placed and o.order_id in self.x2k]
        for ykid, _, _ in younger:
            self._cancel(ykid, now)
        self._submit_limit(kid, side, price, qty, placed)
        for ykid, ytime, yqty in younger:
            self._submit_limit(ykid, side, price, yqty, ytime, post_only=False)
        if younger:
            self.counts["requeued_for_priority"] += len(younger)

    def modify(self, kid: str, side: int, price: float, qty: float, now: dt.datetime) -> None:
        """No amend in the exchange: cancel + resubmit (goes to the back of the queue)."""
        if kid not in self.k2x:
            self.counts["modify_unknown"] += 1
        else:
            self._cancel(kid, now)
            self.counts["modify_as_cancel_replace"] += 1
        if qty > 0:
            self._submit_limit(kid, side, price, qty, now)

    def delete(self, kid: str, now: dt.datetime) -> None:
        if kid not in self.k2x:
            self.counts["delete_unknown"] += 1
            return
        self.counts["delete"] += 1
        self._cancel(kid, now)

    def reconcile_delete(self, kid: str, now: dt.datetime) -> None:
        """Taker mode: Kraken says this maker is gone because of the sweep we just
        executed.  If our engine filled a different order at that price (FIFO
        disagreement), the order is still resting here - cancel it so the book
        matches the feed's post-trade state instead of carrying a ghost."""
        xid = self.k2x.get(kid)
        if xid is not None and xid in self.ex.orders_by_id:
            self.counts["reconciled_cancel"] += 1
            self._cancel(kid, now)
        else:
            self.counts["skipped_maker_event"] += 1
            self._forget(kid)

    def reconcile_modify(self, kid: str, side: int, price: float, qty: float, now: dt.datetime) -> None:
        """Taker mode: Kraken says this maker now has ``qty`` left after the sweep.
        If our engine left it with the same size, nothing to do; otherwise set it."""
        xid = self.k2x.get(kid)
        exists = xid is not None and xid in self.ex.orders_by_id
        target = round(qty / self.lot)
        if exists and self.ex.orders_by_id[xid].size == target:
            self.counts["skipped_maker_event"] += 1
            return
        if exists:
            self._cancel(kid, now)
        else:
            self._forget(kid)
        if target > 0:
            self._submit_limit(kid, side, price, qty, now)
        self.counts["reconciled_replace"] += 1

    def market(self, side: int, qty: float, now: dt.datetime) -> tuple[list[FillMsg], list[str]]:
        """Taker mode: submit one market order; return (taker fills, Kraken ids of makers hit)."""
        cid = self._next_cid()
        self.ex.on_message(now, MarketOrderMsg(TAKER_ID, cid, Side.BUY if side > 0 else Side.SELL,
                                               self._qty_ok(qty)))
        fills, makers, done = [], [], []
        for recipient, reply in self.kernel.drain():
            if isinstance(reply, FillMsg):
                if recipient == TAKER_ID:
                    fills.append(reply)
                else:
                    kid = self.x2k.get(reply.order_id)
                    if kid is not None and kid not in makers:
                        makers.append(kid)
            elif isinstance(reply, DoneMsg) and recipient == MAKER_ID and reply.reason == "filled":
                done.append(reply.order_id)
        for xid in done:
            self._forget(self.x2k.get(xid, ""))
        return fills, makers

    # ---- queries ------------------------------------------------------
    def best(self, side: int) -> Optional[int]:
        return self.ex._best_price(Side.BUY if side > 0 else Side.SELL)

    def levels(self, side: int, depth: int) -> list[tuple[int, int]]:
        return self.ex._levels(Side.BUY if side > 0 else Side.SELL, depth)

    def as_dict(self) -> dict[str, tuple[int, int, int]]:
        out = {}
        for xid, o in self.ex.orders_by_id.items():
            kid = self.x2k.get(xid)
            if kid is not None:
                out[kid] = (1 if o.side is Side.BUY else -1, o.price, o.size)
        return out


# ---------------------------------------------------------------------------


def group_trades(t: DayTable, max_span_us: int = 5_000) -> tuple[list[TradeGroup], dict[int, int], dict[int, int]]:
    """Pair historical trades with the maker-side book events they explain.

    A *group* is one sweep: consecutive trade rows in replay order with the
    same taker side and a total time span of at most ``max_span_us``.  Kraken
    publishes a sweep's trades over a few microseconds and all of its maker
    reductions one or two microseconds later, so maker events are looked up
    at every microsecond the sweep touched plus the next one.

    Returns (groups, exec_at, skip) where
      exec_at[row] = group index to execute when the replay reaches ``row``
      skip[row]    = group index whose fill already explains book row ``row``
    """
    exch_us = t.exch_ns // 1000
    maker_index: dict[tuple[int, int, float], list[int]] = defaultdict(list)
    for i in np.flatnonzero(np.isin(t.etype, (MODIFY, DELETE))):
        maker_index[(int(exch_us[i]), int(t.side[i]), float(t.price[i]))].append(int(i))

    groups: list[TradeGroup] = []
    n = t.n
    i = 0
    while i < n:
        if t.etype[i] != TRADE:
            i += 1
            continue
        side, us0 = int(t.side[i]), int(exch_us[i])
        rows = [i]
        j = i + 1
        while (j < n and t.etype[j] == TRADE and int(t.side[j]) == side
               and int(exch_us[j]) - us0 <= max_span_us):
            rows.append(j)
            j += 1
        g = TradeGroup(us0, side, rows, [float(t.price[r]) for r in rows], [float(t.qty[r]) for r in rows])
        cand_us = sorted({int(exch_us[r]) + d for r in rows for d in (0, 1)})
        for p in sorted(set(g.prices)):
            for us in cand_us:
                g.maker_rows.extend(maker_index.pop((us, -side, p), []))
        g.maker_rows.sort()
        g.exec_row = min([rows[0]] + g.maker_rows)
        groups.append(g)
        i = j

    exec_at = {g.exec_row: k for k, g in enumerate(groups)}
    skip = {r: k for k, g in enumerate(groups) for r in g.maker_rows}
    return groups, exec_at, skip


@dataclass
class TradeCheck:
    """Per trade-group comparison between Kraken's trades and the exchange."""

    n_trades: int
    hist_qty: float
    hist_vwap: float
    exch_qty: float = 0.0
    exch_vwap: float = float("nan")
    price_match: bool = False  # same set of fill prices
    qty_match: bool = False  # same total qty (lot tolerance)
    maker_match: Optional[float] = None  # share of maker ids the exchange filled that Kraken filled
    trade_at_best: Optional[bool] = None  # first trade price == exchange best opposite price before execution
    unmatched: bool = False  # no maker rows found in the feed for this group
    stale: bool = False  # book channel silent for > STALE_NS before this trade (collector gap)


@dataclass
class Checkpoint:
    """One comparison of book A (exchange or refbook) against book B (reference or Kraken snapshot)."""

    kind: str  # 'snapshot' (vs Kraken snapshot) or 'sample' (exchange vs refbook)
    who: str  # 'exchange' or 'refbook'
    best_bid_a: Optional[int]
    best_ask_a: Optional[int]
    best_bid_b: Optional[int]
    best_ask_b: Optional[int]
    depth_a: tuple  # (bid levels, ask levels), each [(price, lots)]
    depth_b: tuple
    n_b: int  # orders in B
    n_only_a: int
    n_only_b: int
    n_qty_diff: int  # ids in both books with different price or qty
    gap_s: float = 0.0  # snapshot checkpoints: seconds of book-channel silence before the snapshot


@dataclass
class ReplayResult:
    mode: str
    symbol: str
    path: str
    tick: float
    lot: float
    n_events: int
    n_snapshots: int
    first_ns: int
    last_ns: int
    exchange_counts: Counter
    refbook_counts: Counter
    checkpoints: list = field(default_factory=list)
    trade_checks: list = field(default_factory=list)
    elapsed_s: float = 0.0


def _view(book, depth: int):
    """(best bid/ask, top-``depth`` levels per side, id -> (side, price, qty)) of a RefBook or ExchangeMirror."""
    return (book.best(1), book.best(-1)), (book.levels(1, depth), book.levels(-1, depth)), book.as_dict()


def _snapshot_view(rows, tick, lot):
    """``_view`` of a snapshot block, plus its price window (lowest bid, highest ask)."""
    rb = RefBook(tick, lot)
    rb.reset(rows)
    window = (min(rb.bids) if rb.bids else 0, max(rb.asks) if rb.asks else 10**12)
    return _view(rb, DEPTH), window


def _compare(a, b, kind: str, who: str, window=None) -> Checkpoint:
    (a_best, a_levels, a_orders), (b_best, b_levels, b_orders) = a, b
    if window is not None:
        # B is a Kraken snapshot = top 100 levels per side.  Kraken does not send
        # deletes for orders that leave that window, so A legitimately holds
        # deeper orders; compare only inside B's price range.
        lo_bid, hi_ask = window
        a_orders = {k: v for k, v in a_orders.items()
                    if (v[0] > 0 and v[1] >= lo_bid) or (v[0] < 0 and v[1] <= hi_ask)}
    common = a_orders.keys() & b_orders.keys()
    return Checkpoint(
        kind, who, a_best[0], a_best[1], b_best[0], b_best[1], a_levels, b_levels,
        n_b=len(b_orders), n_only_a=len(a_orders) - len(common), n_only_b=len(b_orders) - len(common),
        n_qty_diff=sum(1 for k in common if a_orders[k] != b_orders[k]),
    )


def run_replay(t: DayTable, mode: str = "mirror", tick: float = 0.01, lot: float = 1e-8,
               sample_s: float = 1.0) -> ReplayResult:
    """Replay one day.  See the module docstring for the two modes.

    A day file is cut at midnight and starts mid-session, so the book is unknown
    until the first snapshot block: earlier events are skipped and counted
    (``before_first_snapshot``).
    """
    t0 = time.perf_counter()
    ref = RefBook(tick, lot)
    mir = ExchangeMirror(tick, lot)
    res = ReplayResult(mode, t.symbol, t.path, tick, lot, t.n, 0, int(t.exch_ns[0]), int(t.exch_ns[-1]),
                       mir.counts, ref.counts)
    groups, exec_at, skip = group_trades(t) if mode == "taker" else ([], {}, {})

    sample_ns = int(sample_s * 1e9)
    next_sample = None
    etype, side, price, qty, oid, exch_ns, orig_ns, block = (
        t.etype, t.side, t.price, t.qty, t.order_id, t.exch_ns, t.orig_ns, t.block)
    have_book = False
    last_book_ns = 0
    i, n = 0, t.n

    while i < n:
        e = int(etype[i])

        # ---- snapshot block: compare, then re-sync both books ----------------
        if e == SNAPSHOT:
            j = i
            rows = []
            while j < n and etype[j] == SNAPSHOT and block[j] == block[i]:
                rows.append((oid[j], int(side[j]), float(price[j]), float(qty[j]), int(orig_ns[j])))
                j += 1
            res.n_snapshots += 1
            if have_book:
                s_view, s_window = _snapshot_view(rows, tick, lot)
                gap = (int(exch_ns[i]) - last_book_ns) / 1e9
                for who, bk in (("exchange", mir), ("refbook", ref)):
                    cp = _compare(_view(bk, 3 * DEPTH), s_view, "snapshot", who, window=s_window)
                    cp.gap_s = gap
                    res.checkpoints.append(cp)
            ref.reset(rows)
            mir.reset(rows)
            have_book = True
            last_book_ns = int(exch_ns[i])
            next_sample = last_book_ns + sample_ns
            i = j
            continue

        if not have_book:
            mir.counts["before_first_snapshot"] += 1
            i += 1
            continue

        now_ns = int(exch_ns[i])
        now = ns_to_dt(now_ns)

        # ---- taker-mode execution point -------------------------------------
        g_idx = exec_at.get(i)
        if g_idx is not None:
            chk = _execute_group(groups[g_idx], t, mir, now)
            chk.stale = (now_ns - last_book_ns) > STALE_NS
            res.trade_checks.append(chk)

        if e == TRADE:
            if mode == "mirror":
                chk = _trade_vs_best(i, t, mir)
                chk.stale = (now_ns - last_book_ns) > STALE_NS
                res.trade_checks.append(chk)
            i += 1
            continue

        # ---- periodic exchange-vs-refbook samples (book channel time) ---------
        if now_ns >= next_sample:
            res.checkpoints.append(_compare(_view(mir, 3 * DEPTH), _view(ref, DEPTH), "sample", "exchange"))
            while next_sample <= now_ns:
                next_sample += sample_ns

        # ---- book events -----------------------------------------------------
        last_book_ns = now_ns
        k, s, p, q = oid[i], int(side[i]), float(price[i]), float(qty[i])
        if e == ADD:
            ref.add(k, s, p, q, int(orig_ns[i]))
            mir.add(k, s, p, q, now, placed=ns_to_dt(int(orig_ns[i])))
        elif e == MODIFY:
            ref.modify(k, s, p, q, int(orig_ns[i]))
            if i in skip:
                mir.reconcile_modify(k, s, p, q, now)
            else:
                mir.modify(k, s, p, q, now)
        elif e == DELETE:
            ref.delete(k)
            if i in skip:
                mir.reconcile_delete(k, now)
            else:
                mir.delete(k, now)
        i += 1

    res.elapsed_s = time.perf_counter() - t0
    return res


def _trade_vs_best(i: int, t: DayTable, mir: ExchangeMirror) -> TradeCheck:
    """Mirror mode: does the historical trade price equal our best opposite quote?"""
    best = mir.best(-int(t.side[i]))
    return TradeCheck(n_trades=1, hist_qty=float(t.qty[i]), hist_vwap=float(t.price[i]),
                      trade_at_best=None if best is None else best == round(float(t.price[i]) / mir.tick))


def _execute_group(g: TradeGroup, t: DayTable, mir: ExchangeMirror, now: dt.datetime) -> TradeCheck:
    """Taker mode: submit the group's total quantity as one market order and compare."""
    hist_qty = float(sum(g.qtys))
    chk = TradeCheck(n_trades=len(g.rows), hist_qty=hist_qty, unmatched=not g.maker_rows,
                     hist_vwap=sum(p * q for p, q in zip(g.prices, g.qtys)) / hist_qty if hist_qty else float("nan"))
    best = mir.best(-g.side)
    chk.trade_at_best = None if best is None else best == round(g.prices[0] / mir.tick)
    if chk.unmatched:
        mir.counts["trade_unmatched"] += 1
        return chk  # cannot execute without double counting the maker events
    fills, makers = mir.market(g.side, hist_qty, now)
    mir.counts["trade_groups_executed"] += 1
    xq = sum(f.size for f in fills)
    chk.exch_qty = float(xq)
    chk.exch_vwap = float(sum(f.price * f.size for f in fills) / xq) if xq else float("nan")
    chk.price_match = (tuple(sorted({round(f.price, 10) for f in fills}))
                       == tuple(round(p, 10) for p in sorted(set(g.prices))))
    chk.qty_match = abs(xq - hist_qty) <= mir.lot * 1.5
    # maker identity: did we fill the orders Kraken filled?
    hist_makers = {t.order_id[r] for r in g.maker_rows}
    if makers:
        chk.maker_match = sum(1 for k in makers if k in hist_makers) / len(makers)
    return chk
