"""Reference order-book reconstruction.

A deliberately simple, exchange-independent book: a dict of live orders
plus per-price totals.  It applies the Kraken events literally (add /
modify = set qty / delete) and keeps every data-quality counter.  The
exchange replay is compared against it; if the two disagree, the
difference is caused by the exchange's rules (or by the way we map
events onto exchange messages), not by the data.

Prices are kept in integer ticks and quantities in integer lots so that
comparisons with ``Exchange`` are exact.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field


@dataclass(slots=True)
class RefOrder:
    side: int  # +1 bid, -1 ask
    price: int  # ticks
    qty: int  # lots
    t: int  # original placement time (ns), for FIFO ordering


@dataclass
class RefBook:
    tick: float = 0.01
    lot: float = 1e-8
    orders: dict[str, RefOrder] = field(default_factory=dict)
    bids: dict[int, int] = field(default_factory=dict)  # price -> total lots
    asks: dict[int, int] = field(default_factory=dict)
    counts: Counter = field(default_factory=Counter)

    # ---- unit conversion ----------------------------------------------
    def to_ticks(self, price: float) -> int:
        return int(round(price / self.tick))

    def to_lots(self, qty: float) -> int:
        return int(round(qty / self.lot))

    # ---- event application --------------------------------------------
    def reset(self, rows: list[tuple[str, int, float, float, int]]) -> None:
        """Replace the whole book with a snapshot block.

        rows: (order_id, side, price, qty, orig_ns)
        """
        self.orders.clear()
        self.bids.clear()
        self.asks.clear()
        for oid, side, price, qty, t in rows:
            self._insert(oid, side, self.to_ticks(price), self.to_lots(qty), t)

    def add(self, oid: str, side: int, price: float, qty: float, t: int) -> str:
        p, q = self.to_ticks(price), self.to_lots(qty)
        cur = self.orders.get(oid)
        if cur is not None:
            if cur.price == p and cur.side == side and cur.qty == q:
                self.counts["add_duplicate"] += 1
                return "duplicate"
            # price amendment without a preceding delete, or re-entry with new qty
            self._remove(oid)
            self.counts["add_replace"] += 1
            self._insert(oid, side, p, q, t)
            return "replace"
        self._insert(oid, side, p, q, t)
        self.counts["add"] += 1
        return "add"

    def modify(self, oid: str, side: int, price: float, qty: float, t: int) -> str:
        cur = self.orders.get(oid)
        q = self.to_lots(qty)
        if cur is None:
            # an order we never saw (outside the window when it was placed)
            self.counts["modify_unknown"] += 1
            if q > 0:
                self._insert(oid, side, self.to_ticks(price), q, t)
            return "unknown"
        if q <= 0:
            self._remove(oid)
            self.counts["modify_to_zero"] += 1
            return "zero"
        book = self.bids if cur.side > 0 else self.asks
        book[cur.price] += q - cur.qty
        if q > cur.qty:
            self.counts["modify_up"] += 1
        else:
            self.counts["modify_down"] += 1
        cur.qty = q
        return "modify"

    def delete(self, oid: str) -> str:
        if oid not in self.orders:
            self.counts["delete_unknown"] += 1
            return "unknown"
        self._remove(oid)
        self.counts["delete"] += 1
        return "delete"

    # ---- queries ------------------------------------------------------
    def best(self, side: int):
        book = self.bids if side > 0 else self.asks
        if not book:
            return None
        return max(book) if side > 0 else min(book)

    def levels(self, side: int, depth: int) -> list[tuple[int, int]]:
        book = self.bids if side > 0 else self.asks
        prices = sorted(book, reverse=side > 0)[:depth]
        return [(p, book[p]) for p in prices]

    def as_dict(self) -> dict[str, tuple[int, int, int]]:
        """order_id -> (side, price_ticks, qty_lots)"""
        return {k: (o.side, o.price, o.qty) for k, o in self.orders.items()}

    # ---- internals ----------------------------------------------------
    def _insert(self, oid: str, side: int, p: int, q: int, t: int) -> None:
        self.orders[oid] = RefOrder(side, p, q, t)
        book = self.bids if side > 0 else self.asks
        book[p] = book.get(p, 0) + q

    def _remove(self, oid: str) -> None:
        o = self.orders.pop(oid)
        book = self.bids if o.side > 0 else self.asks
        left = book[o.price] - o.qty
        if left <= 0:
            del book[o.price]
        else:
            book[o.price] = left
