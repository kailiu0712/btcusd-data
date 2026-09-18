# Book shape, mid-price volatility and trade volume

Three stylized facts, four datasets, one methodology applied identically to all
of them. Start with **[`summary.md`](summary.md)** — it answers the three
questions per exchange × asset and points at everything else.

```
python src/run_all.py            # tests 1-3, ~3 min from cold
python src/run_all.py --fresh    # ignore the cache and re-reconstruct
python src/run_test4.py          # test 4, ~20 min from cold, cached after
python src/run_test5.py          # test 5, ~16 min from cold, cached after
```

Cold runs take about three minutes end to end: 61 M raw rows read, the Kraken L3
book reconstructed twice (49 s for BTC, 11 s for SOL, warm-up included), and
every table and figure rebuilt. Subsequent runs reuse `cache/`.

## Layout

| path | contents |
|---|---|
| `data/` | the only input. Nothing is read from outside it. |
| `tables/` | every number behind every figure, as CSV |
| `figures/` | 48 PNGs: 11-12 per dataset plus 4 comparisons |
| `logs/` | run log and the two validation reports |
| `cache/` | intermediate tapes, parquet; safe to delete |
| `summary.md` | the answers |

## Source

| module | role |
|---|---|
| `src/vsconfig.py` | datasets, clock convention, every threshold, and why each one is what it is |
| `src/krpass.py` | Kraken L3 pass — drives the project's existing kernel, unmodified |
| `src/cbpass.py` | Coinbase L2 pass — coherence filter over already-reconstructed images |
| `src/measures.py` | feed liveness, clock grids, and the three tests |
| `src/figures.py` | all plotting |
| `src/summarize.py` | `summary.md`, with every verdict computed rather than asserted |
| `src/run_all.py` | driver for tests 1-3 |
| `src/test4_flow.py` | test 4: level-by-level arrival, cancellation, turnover |
| `src/figures_flow.py` | test 4 plotting |
| `src/summarize_flow.py` | the test 4 section of `summary.md` |
| `src/run_test4.py` | driver for test 4 |
| `src/check_fill_tolerance.py` | validation: how much the fill/cancel split moves with the matching tolerance |
| `src/test5_cst.py` | test 5: Cont-Stoikov-Talreja arrival and cancellation rates |
| `src/figures_cst.py` | test 5 plotting |
| `src/summarize_cst.py` | the test 5 section of `summary.md` |
| `src/run_test5.py` | driver for test 5 |
| `src/check_flush_equivalence.py` | validation: the read-out does not perturb the kernel |
| `src/check_shape_vs_snapshot.py` | validation: the rank ladder, and the reconstruction vs the exchange's own book |
| `src/check_shape_weighting.py` | validation: 1 s clock grid vs exact time weighting vs event weighting |

## Where to start per market

Two headline plots and one table per exchange × asset:

```
figures/sigma2A_vs_tau_<key>.png      volatility against horizon
figures/sigma2A_over_time_<key>.png   volatility at tau = 1 s, hour by hour
tables/summary_<key>.csv              levels 1-10 both sides, sigma at every
                                      tau, and the trade-rate figures
```

Both plots use **estimator 2A** only — the price-change second moment. All
three estimators were measured first and agree to within 0.7% at every horizon
on every dataset, so one line carries all of them. The four-panel
`volatility_tau_*.png` is kept as the evidence for that claim, and 2B and 2C
remain in `volatility_by_tau.csv`.

`summary_<key>.csv` is long-format — one row per measurement, with `side`,
`level` and `tau_seconds` filled in only where they apply — because the three
blocks it holds are indexed by different things and a wide table would be mostly
empty cells.

## Why test 4 runs separately

Tests 1-3 sample the book - one state a second, which is all a *level* average
needs. Test 4 measures **gross flow**, and gross flow cannot be recovered from a
subsample: an add and a cancel between two sampled states net out and vanish. So
it visits every coherent book state, 23 M packet closes on Kraken BTC alone, and
that costs minutes rather than seconds. It caches, and it leaves tests 1-3
untouched.

Its two design decisions, both of which would be easy to get wrong:

- **Flow is diffed by price, never by rank.** Ranks re-label themselves whenever
  the touch moves; a rank-by-rank difference would read that re-labelling as a
  torrent of liquidity arriving and leaving. Two consecutive states are merged
  on tick, an increase is booked at that tick's rank *after* the update and a
  decrease at its rank *before*, and a tick whose quantity did not change
  contributes nothing however far its rank moved.
- **A removal is not a cancellation until the trade channel says it isn't.** The
  feed reports a consumed maker order exactly as it reports a pulled one. Each
  removal is claimed against fills at the same price, side and time; the
  remainder is the cancellation. On Kraken 98% of traded quantity finds a
  passive removal, so the split is solid. On Coinbase the two channels are not
  on the same clock and the matched share is lower - read its cancellation
  numbers as non-executed depth removal, and see `level_flow_diagnostics.csv`.

## Test 4 and test 5 measure the same thing on different axes

Both ask how fast liquidity arrives and leaves at each level. They differ in
what "level" means, and that turns out to matter more than the estimator does.

- **Test 4** indexes by **rank from the own-side touch**: L1 is the best quote,
  L2 the next occupied price. A price with no quantity does not exist and the
  ranks close up behind it, so "L2" is one tick away in a dense book and fifty
  in a sparse one. Averaging three days over that coordinate flattens the
  profile from L2 outward, and on Coinbase it also runs into the ten-level
  window: 75% of the movement at L10 is the window edge, not the book.
- **Test 5** indexes by **distance in ticks from the opposite best quote**, the
  coordinate Cont, Stoikov and Talreja (2010) use. An empty level is still a
  level, ten ticks sits well inside every feed's published window, and the
  curves separate cleanly instead of sitting flat.

Algebraically their cancellation rates are the same hazard - substitute CST's
`Q_i` and theta reduces to cancelled quantity over the depth integral. Only the
axis differs. **Test 5 is the one to read**; test 4 is kept because it answers
the level-rank question as posed, and because the contrast between them is the
clearest evidence for why the coordinate matters.

## Two things worth knowing before reading any number

**The Kraken book is reconstructed by the project's existing kernel, not by new
code.** `sfcore/book.py` is imported and never touched. The one thing this
module adds is a way to read a *full-depth* state out of it: the kernel only
evaluates the book at packet boundaries, so at each sampling instant an inert
row is spliced into the stream, which makes the kernel run its ordinary packet
close. That splice was verified to leave the quote tape identical row for row
and every kernel diagnostic unchanged — `logs/flush_equivalence.txt`.

**The book is averaged on two clocks, and they are different questions.** The
headline uses the **time clock** - a sample every 1 s, so each counts for an
equal slice of wall-clock time: "what is in the book at a random moment". The
**event clock** samples every N-th book update, so each state counts once
however briefly it held: "what is in the book at a random update". Both are
shipped (`book_shape_top{10,20}_event_clock.csv`,
`book_shape_clock_comparison.csv`, `book_shape_clocks_*.png`,
`compare_book_shape_clocks.png`), and the difference is not cosmetic — : the level-10 / level-1 ratio moves by -15% to +18%, and not
in the same direction on every feed, because an event is a book update on
Kraken and mostly a trade on Coinbase. The time clock is the default because an
arriving order meets the book at a clock moment; the 1 s grid was verified to
recover the exact time-weighted mean to within 0.6% and to be converged.
`logs/shape_weighting.txt`.

**A feed gap means the feed sent nothing, not that the price did not move.**
These four feeds differ by 35× in message rate, so five seconds of silence is an
outage on Kraken BTC and a quiet morning on Coinbase SOL. The threshold is set
per feed from its own arrival process. Defining it the other way — as absence of
price change — would have discarded a third of the Coinbase SOL sample, and it
is the calmest third, which would have biased both volatility and volume per
second upward. See `GAP_MIN_S` in `src/vsconfig.py`.
