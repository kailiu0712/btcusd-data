# Progress record — porting proxy.ipynb and "Stylied facts ZJ.pdf" tests into sfcore/sffacts

Working log for the 2026-09-05 revision. Written so a later reviewer can see
what was added, why, what convention each new number uses, and what was
deliberately left out.

---

## 0. Task as received

1. Read `proxy.ipynb` and `Stylied facts ZJ.pdf`; find every test in them that
   the main framework (`sfcore` + `sffacts`) does not already run.
2. Implement the missing ones in suitable stylized-fact categories.
3. For any test that involves a metaorder proxy, emit **three** versions:
   - the framework's current proxy (same-sign local runs),
   - the notebook's N=6 random-trader mapping, **without** its `I_norm > 0`
     pre-filter,
   - the proxy of the local `Maitrier et al. (2025).pdf`.
4. Axis scales should resemble proxy.ipynb / ZJ for overlapping tests.
5. Keep the implementation clean; log progress here.
6. (follow-up) Archive the existing `results/` before a fresh full run.

---

## 1. Inventory: what the two sources test, and what the framework already had

The ZJ deck is almost entirely images, so all 14 slides were rendered to PNG and
read visually — the axis conventions (ticks vs bps, linear vs log, price units
vs bps, level index vs distance) are only visible in the figures, not in the
extractable text.

### 1.1 `Stylied facts ZJ.pdf` (14 slides, BTC/ETH/SOL/DOGE, 2026-08-25)

| Slide | Test | Status before this revision |
|---|---|---|
| p1–2 | Order-book snapshot illustration | descriptive; not a test |
| p3 | Summary statistics: mean price, mean quoted spread ($ / bps), mean total volume at best quote, mean/median **interarrival time (ms)**, mean size of best-quote orders | **partly missing** — no interarrival statistic anywhere in the framework |
| p4 | Intraday activity / liquidity profile | covered: `fact17_time_of_day`, `fact06` hourly |
| p5 | Spread distribution **in ticks**, 1…9, ≥10, with the 1-tick share | **missing presentation** — `fact06` is bps, log-log |
| p6 | L1 depth distribution (volume at best quote), log-x | **missing** — `fact05` reports bps-band depth, never L1 |
| p7 | Volume profile: mean level depth vs distance to opposite best (ticks), L0…L9 | **missing**; the exact per-level form is not reconstructible from the cached tapes (see §4) |
| p8 | Δmid ~ OFI at **1/5/10/30/60 s clock** windows: R², β, t-stat | **missing clock version** — `fact08` uses 50-quote-event blocks |
| p9 | OFI vs TFI vs joint model, R² comparison | **missing** — no TFI anywhere |
| p10 | β ~ 1/depth across depth quintiles at Δt = 10 s | partly — `fact08` uses depth quartiles of 10 bps total depth on event blocks, log-log axes, no 1/depth form |
| p11 | Trade-sign autocovariance C(l), log-log | covered: `fact10_sign_memory` |
| p12 | Lag-l impact R(l), lags 1…80, linear-x / log-y, **price units** | partly — `fact09` has R(l), but in bps on a log lag axis |
| p13 | R(v,1) conditioned on normalised volume v/V̄_best | partly — `fact09` conditions on size quintiles, not on v/V̄_best |
| p14 | R±(1) conditioned on ε_{t−1}ε_t = ±1 | **missing** |

### 1.2 `proxy.ipynb` (14 cells; saved output is DOGE_USD, 2026-08-25)

| Cell | Test | Status before this revision |
|---|---|---|
| 1 | Synthetic metaorders, N=6 random traders, per-trader same-sign runs | present as an alternative in `fact_meta_compare.py` (added 2026-09-04) |
| 2 | **Continuous broken power law** I/σ_D vs Q/V_D, 45 log bins, SEM-weighted → x_c, δ₁, δ₂, Y | **missing** — the framework fits a single power law and a log model on 30 fixed bins |
| 3, 4 | Duration dependence: Y = I_norm/Q_norm^δ₂ vs T, 20 log bins, WLS → γ; theory line T^(0.5−δ₂) | **missing** — `fact_meta_impact` only scatters impact against duration |
| 5 | Execution trajectory vs φ, normalised, log-log, with φ^δ₂ / √φ / linear references | partly — `fact_meta_compare` has an equal-parent φ trajectory, but in raw bps on linear axes |
| 6 | Post-completion decay on z = t/T ∈ [1,2] plus a propagator fit from the empirical peak → β | **missing** — the framework decays in absolute seconds; `fact_meta_compare` has a z grid but no propagator fit |
| 7 | Robustness: shuffle trade directions, rebuild, overlay on the same bins | **missing** — the framework has a random-start drift control, which is a different null |
| 8, 9 | σ(τ) = std(r_τ) on a 100 ms grid, 0.2–60 s → H; H_diff for τ ≥ 2 s; closure γ = H − δ₂ | **missing** — `fact11` has variance ratios, never σ(τ) ~ τ^H |
| 11 | Local volume-clock exponent ν: V_window ~ T^ν; closure γ = H − δ₂·ν | **missing** |
| 12, 13 | Q–T endogeneity: ρ(log Q, log T), joint OLS with interaction (HC3), raw and centred | **missing** |

---

## 2. What was added

Six new modules, all analysis-stage only: they read the cached tapes, import no
book code, and need neither numba nor a re-ingest.

| New module | Covers | Category |
|---|---|---|
| `sffacts/fact18_return_scaling.py` | notebook cells 7, 9 | price diffusion (extends fact 11) |
| `sffacts/fact19_arrivals.py` | ZJ p3 | new: arrival process + market summary statistics |
| `sffacts/fact20_book_shape.py` | ZJ p5, p6, p7 | book shape (extends facts 5 and 6) |
| `sffacts/fact08b_ofi_tfi.py` | ZJ p8, p9, p10 | order-flow imbalance (extends fact 8) |
| `sffacts/fact09b_conditional_response.py` | ZJ p12, p13, p14 | trade response (extends fact 9) |
| `sffacts/fact_meta_notebook.py` | notebook cells 2–7, 11, 12, 13 | metaorder proxy (facts 1–4), **three constructions** |

One new shared module, `sfcore/fits.py`, holds the estimators the two source
documents use: `wls_loglog`, `ols_hc3`, `fit_broken_power_law`,
`fit_propagator_decay`, `volatility_scaling`. It is numpy-only — no scipy, no
statsmodels — because both awkward fits are non-linear in exactly one
parameter, and conditioning on that parameter leaves an exact weighted
least-squares solve:

- the broken power law is linear in (c, δ₁, δ₂) once the breakpoint u_c is
  fixed, so u_c is found on a dense grid and the rest solved in closed form;
- the propagator is linear in I₀ once β is fixed, likewise.

Both therefore reach the same optimum a bounded optimiser would, with no
starting values, no bounds, and no `maxfev` failure mode. `ols_hc3` was checked
against a hand-rolled HC3 reference to machine precision, `fit_broken_power_law`
and `fit_propagator_decay` against planted parameters, and `volatility_scaling`
against a simulated random walk (recovers H = 0.501 against a truth of 0.5).

Only two lines of pre-existing code changed: a public `load_analysis_rows`
wrapper was added to `fact_meta_compare.py` so the new metaorder module measures
*the same verified rows* rather than re-implementing the loader, and the new
modules were registered in `config.ENABLED_FACTS`.

---

## 3. Conventions fixed for the new code (read this before comparing numbers)

- **No `I_norm > 0` pre-filter.** This was the explicit instruction, and it
  matters: the notebook's filter is a selection on the outcome, so it estimates
  the impact of metaorders that happened to be followed by a favourable move
  rather than the average signed impact of a metaorder. Every primary curve
  keeps negative and zero impacts. The notebook's selection is still computed
  as `selection = positive_only`, so the size of the distortion is visible
  instead of hidden.
- **Fitting with signed data.** A log-space fit cannot consume a non-positive
  number. The fits therefore run on *bin means*, and every bin whose mean is
  ≤ 0 is dropped and counted (`size_bins_dropped_nonpositive`). No individual
  observation is filtered. On the log-log size panel, negative bin means are
  drawn as hollow downward triangles at |y| rather than folded into the
  positive cloud.
- **A stable companion to the broken fit.** A free breakpoint can park itself
  among the sparse bins at one end of the range and fit δ₂ to a handful of
  noise points, which silently swaps the meaning of the two branches. Two
  guards: the scan must leave ≥ 15% of the bins on each side, and a single
  power law is fitted on the *same* bins and weights and reported next to the
  broken one. Where the two disagree the breakpoint, not the data, is carrying
  the fit — and one case out of fourteen does exactly that (§6).
- **Metaorder endpoints.** Primary is the notebook's: impact is
  `sign * (mid_last_child − mid_first_child) / mid_first_child`, each mid being
  the exchange-time-aligned pre-trade mid on the trade tape. That excludes the
  last child's own effect, so `impact_next_norm` — measured to the pre-trade mid
  of the next aggressive order after completion, as `fact_meta_compare` does —
  is carried in the same table as a sensitivity. Neither is "correct"; they
  answer different questions and both are reported.
- **Daily scales.** V_D and σ_D = (max mid − min mid)/first mid are computed per
  UTC day and parents are built per day, exactly as the notebook does. Midnight
  is an artificial boundary for a 24/7 market: that is a stated convention, not
  a market fact.
- **Seed replicates are not independent samples.** Three seeds are run for the
  two randomised constructions; their spread measures construction sensitivity
  on one market sample, and is labelled as such wherever it is plotted.
- **Time weighting vs event weighting.** `fact19` and `fact20` weight each
  quote-tape row by the time until the next one. Because the tape emits a row
  whenever the best price *or* either best size changes, the top of book is
  exactly piecewise-constant between rows, so this is an exact time average
  rather than a sample. Both weightings are reported, and they differ a lot
  (§6).

---

## 4. Deliberately not implemented, with the reason

- **ZJ p7 in its exact per-level form** — mean depth of level L0…L9 against that
  level's distance to the opposite best. The cached tapes carry cumulative depth
  in six bps bands and the top-of-book sizes, not the quantity resting at each
  of the 100 published levels, so the per-level curve cannot be recovered
  without extending the ingest kernel and re-reading 177M raw rows.

  What is implemented instead answers the same question on the data that
  exists: time-weighted mean incremental depth per bps shell ([0,1], (1,2],
  (2,5], (5,10], (10,20], (20,50] bps), **divided by the shell's width in
  ticks**, plotted against the shell's distance to the opposite best. Dividing
  by the width is what makes it readable — the bands are 1, 1, 3, 5, 10 and 30
  bps wide, so raw shell totals rise and fall mostly because of bandwidth — and
  depth per tick is depth per price level, which is the quantity ZJ plot. It is
  built from the all-packet `depth_sum` accumulator, so it is unconditional and
  uses every packet.

  It is still not a per-level curve: each point averages over a band of levels,
  the bands are geometrically rather than evenly spaced (hence log axes where ZJ
  use linear), and the innermost band mixes the touch with everything within
  1 bp. Shape and side asymmetry compare; a point-by-point reading does not.
  Flagged on the figure and in the module docstring.

- **Cross-asset comparison.** ZJ show BTC/ETH/SOL/DOGE on 2026-08-25; the
  notebook's saved output is DOGE_USD on the same date. This framework has
  Kraken BTC/USD for 2026-07-18…24 and 2026-07-26…08-02. The new outputs are
  therefore **not** a reproduction of either document's numbers — different
  instrument, different window, different reconstruction. They are the same
  measurements run on this dataset, and each figure that has a counterpart
  carries the source document's figure in its caption as a reference point
  rather than a target.

---

## 5. Chronological log

1. **Read both sources.** All 14 ZJ slides rendered to PNG and read visually;
   all 14 notebook cells read as source. Coverage tables in §1 built from that.
2. **Found the analysis stage could not import.** `sfcore/tapes.py` imports
   `sfcore/book.py`, which imports `numba`, which was not installed for this
   interpreter (Python 3.14). Installed `numba` 0.67.0, `tqdm`, and `tabulate`
   (the last is needed by `Output.save_table`, which writes Markdown via
   `DataFrame.to_markdown`). No code change was needed for any of them.
3. **Fixed `config.DATA_DIR`.** It pointed at `<repo parent>/data/Kraken_bitcoin_l3`,
   which no longer exists — the project was moved under `CALM/`. Harmless while
   `USE_CACHED_TAPES` is True, but it would break any re-ingest. Now
   `CALM/Kraken_bitcoin_l3`, verified to exist.
4. **Wrote and unit-checked `sfcore/fits.py`** against planted parameters and a
   hand-rolled HC3 reference.
5. **Wrote the five direct-market modules** (`fact18`, `fact19`, `fact20`,
   `fact08b`, `fact09b`) and smoke-tested each against the cached tapes.
6. **Wrote `fact_meta_notebook.py`**, the three-construction battery, and
   iterated on three real defects the first outputs exposed: the propagator
   returning NaN whenever the response had not turned over by z = 2 (now also
   fitted from the pre-declared completion point, with a
   `decay_still_rising_at_z2` flag); the free breakpoint hiding in sparse tail
   bins (guards plus the single-slope companion, §3); and negative bin means
   being folded into |y| on the log panel (now drawn distinctly).
7. **Archived the previous run** to `results/archive_2026-08-29_run/` with a
   README explaining which numbers may and may not be compared, then ran the
   framework end to end from the cached tapes.

   The run finished clean (exit 0, no `FAILED` section): **21 sections, 71
   figures, 89 tables in 300 s of analysis**, ingest skipped because the tapes
   were cached. All twenty enabled facts ran, the six new ones among them.
   Outputs are in `results/normal`, `results/stress`, `results/comparison` and
   `results/metaorder_comparison`, indexed by `results/manifest.json` and
   summarised in `results/SUMMARY.md`.

---

## 6. What the new measurements say (BTC/USD, this dataset)

Recorded here because several results contradict the source documents, and the
contradiction is the point of running them.

- **OFI vs TFI (ZJ p8–p10) comes out the other way round.** On the normal week
  OFI alone explains R² = 0.31 (1 s) rising to 0.61 (60 s) of the contemporaneous
  mid change, while TFI alone reaches only 0.03–0.07, and adding TFI to OFI buys
  ~0.002. ZJ report the reverse ordering on all four pairs and conclude cryptos
  are "trade-driven instead of quote-driven". The OFI slope here is also
  *positive* (~1.0–1.1 USD per BTC) and rises with 1/depth, both as
  Cont-Kukanov-Stoikov predict, where ZJ found a significant **negative** BTC
  slope at 10–60 s. The most likely explanation is the OFI input rather than the
  market: this framework's OFI is built from a full L3 reconstruction evaluated
  at packet boundaries with exchange-time alignment, and a shallow or
  latency-jittered quote source would attenuate and can invert it. Worth
  stating, not worth resolving from one side.
- **R±(1) reproduces ZJ's direction but not their reading.** R+(1) = 1.765 USD
  against R−(1) = 1.374 USD on the normal week, so continuation trades do move
  the price more, as ZJ found. But the two subsamples sit in different book
  states — mean pre-trade spread 0.102 bps vs 0.048 bps — and once each response
  is expressed in units of the spread it faced the ordering **reverses**
  (5.3 vs 8.7 half-spreads). The raw gap is therefore not by itself evidence
  that "cryptos trend more than expected"; `fact09b` reports both.
- **Time weighting changes the spread picture materially.** The book is one tick
  wide 97.6% of the *time* but only 80.2% of top-of-book *updates* — the market
  updates far more often while the spread is wide. Reporting only one of the two
  would misstate the book by 17 percentage points.
- **The three proxy constructions disagree, and by how much is the finding.**
  Single-slope size exponents on the normal week: `current_run` 0.20,
  `random_n6` 0.23 (seed spread ±0.005), `maitrier_threshold` 0.15. All three
  are well below the square-root value of 0.5, and all three are far below what
  the notebook's positive-only filter produces on the same parents — the filter
  moves `current_run` from 0.17 to 0.32, i.e. it roughly doubles the apparent
  concavity exponent. That is the single largest methodological effect in the
  battery, and it is the one the instruction asked to remove.
- **The shuffled-sign null behaves.** Original signs give a size curve rising
  from ~0 to 0.02 I/σ_D; the same pipeline on permuted signs sits flat on zero
  across the whole range.
- **One fit out of fourteen is pathological and says so.** stress /
  `maitrier_threshold` / seed 71 puts its breakpoint at Q/V_D ≈ 9e-4, deep in
  the sparse tail, and returns δ₂ = −0.35 where the single-slope companion on
  the same bins gives 0.19. The comparison figure plots both bars precisely so
  this is visible rather than averaged into the headline.
- **The scaling closure does not close.** For `random_n6` on the normal week the
  empirical γ ≈ 0.24 against 0.5 − δ₂ ≈ 0.29, H − δ₂ ≈ 0.35 and H − δ₂ν ≈ 0.52
  (H = 0.56 from fact 18, ν = 0.19). The residual is reported; no parameter was
  tuned to shrink it.

None of the above is a claim about crypto markets in general. It is two weeks of
one instrument on one venue, and the `current_run` / `random_n6` /
`maitrier_threshold` split exists precisely because facts 1–4 are proxy
evidence, where the construction is a variable rather than a fixed choice.

---

## 7. Revision 2 (same day): three additions, nothing else changed

Requested explicitly: keep the BTC linear execution trajectory exactly as
measured — it is a property of the instrument, not a defect to be corrected —
and add three things without touching anything else.

### 7.1 `sffacts/fact08c_realtime_ofi.py` (new)

Real-time (wall-clock) OFI over **1, 5, 10, 30, 60, 300 and 600 s**, reporting
the three numbers ZJ p8 tabulate: **beta, its t-statistic, and R-squared**.
`fact08` aggregates over 50 *quote events*, which lasts a few seconds when busy
and a minute when quiet, so its coefficient is not comparable with a per-second
one; event-time reference rows (blocks of 10/50/200/1000 quote events, same
endpoint convention) are included in the same table to make that contrast
visible.

`fact08b` is untouched. Because both modules build the same panel, `_panel`
**asserts at runtime** that its `ofi_btc` and `dmid_usd` columns match
`fact08b._window_panel` exactly at the five overlapping horizons, so the two
cannot silently drift apart. That check passes.

What the extended grid shows that the 1–60 s grid could not: the relation
**peaks and then decays**. Normal week R-squared 0.31 → 0.61 at 60 s → 0.46 at
600 s, with beta peaking near 1.12 at 10–30 s and falling to 0.64 at 600 s.
The contemporaneous OFI-return link is a roughly one-minute phenomenon.

### 7.2 TFI under four definitions (in `fact08c`)

ZJ never state their TFI definition, and it matters more than the clock. Four
regressors on one identical window partition:

| definition | R² at 10 s (normal) | incremental R² over OFI |
|---|---|---|
| `signed_volume_btc` (fact08b's choice) | 0.045 | 0.003 |
| `signed_notional_usd` | 0.045 | 0.003 |
| `signed_sqrt_volume` | 0.093 | 0.009 |
| **`signed_trade_count`** | **0.212** | **0.034** |

Volume and notional coincide to three decimals, as they must — R² is invariant
to rescaling a regressor, so they can differ only through within-window price
variation. Count is a genuinely different regressor and is the strongest,
because BTC sizes are so heavy-tailed (p99/median ≈ 700×, top 1% of orders =
39.5% of volume) that a volume-weighted regressor is dominated by a handful of
prints. The table flags which definition lands closest to ZJ p9's published BTC
value of ≈0.166; it is `signed_trade_count` in both regimes.

This does **not** overturn the earlier finding — OFI still leads on every
definition and every day — but the honest gap at 10 s is ~2.5×, not the ~11×
that reporting signed volume alone implies.

### 7.3 ZJ-style depth figure (added to `fact20`, existing outputs unchanged)

New figure `fact20_zj_style_depth__<regime>.png`, laid out like ZJ p6 and p7:

- **Left, ZJ p6**: L1 depth as a log-x histogram in lots (1 lot = 0.0001 BTC)
  with a mean/median/P90 box. Pooled across both sides, because ZJ's p6 is
  per-side — their BTC mean of 1,433.8 lots is exactly the "Mean Size of Best
  Quote Orders" from their p3 table, i.e. half the total at the touch.
  `_l1_depth_table` keeps reporting the two sides separately for the original
  panel; this is an additional pooled view, not a replacement.
- **Right, ZJ p7**: depth **per price level** (= per tick, the same quantity as
  ZJ's y-axis) in lots against distance to the opposite best in ticks, on
  linear axes, bid blue / ask red, each band labelled.

One honest addition beyond ZJ: bands whose inner edge already sits past 95% of
the visible book are drawn with **hollow markers on a shaded background** and
carry an `at_window_edge` flag in `fact20_depth_profile__*.csv`. On this feed
the 20–50 bps band is entirely in that regime — the collapse there is the
100-level publication window running out, not the market thinning, and without
the flag it reads as a liquidity cliff that does not exist.

The substitution caveat from §4 still stands: each point averages a bps band
rather than a single level, so this is the nearest measurable analogue of ZJ
p7, not a reproduction.

### 7.4 `fact08b` R-squared panel switched to the count TFI

The "Explanatory power: OFI vs TFI" bars now use **signed trade count**, the
strongest of the four definitions measured in `fact08c`, with the signed-volume
version kept as a dashed outline so the change of definition is visible rather
than silent. The regime-comparison panel switched too.

What did *not* change, deliberately:

- the **slope** panel still uses signed volume, because a coefficient carries
  units. OFI is USD per BTC of imbalance; a count-based TFI is USD per net
  trade. Those cannot share an axis, whereas R-squared is unit-free and the
  two definitions are directly comparable there;
- every existing row of `fact08b_ofi_tfi_models__*.csv` is retained. The count
  models are added as new `TFI_count` and `OFI+TFI_count` rows, so nothing that
  referenced the old output breaks.

Cross-check: `fact08b`'s `TFI_count` R-squared at 10 s (normal) is 0.211493,
identical to `fact08c`'s `signed_trade_count` figure computed through a
separate code path.

With the count definition the joint model gains materially more than it did
with volume - at 10 s, R-squared 0.5225 (OFI alone) to 0.5564 (joint), an
increment of 0.034 against 0.003 for signed volume.

---

## 8. Revision 3: Fact 22, order-timing regularity (new)

`sffacts/fact22_order_timing.py` searches the aggressive-order stream for fixed
intervals — the footprint a scheduling algorithm leaves — as a route to
identifying metaorder children directly rather than assembling them randomly.

Four tests: 1 ms inter-arrival histogram against a local baseline; per-day
Rayleigh phase test at pre-declared round periods **plus incommensurate
controls**; Bartlett periodogram (10 ms bins, Hann window, per day, averaged);
and repeated-clip regularity (identical size + side within a day, CV of gaps
against a uniform-placement null).

**Calibrated before use.** On simulated data: Poisson gives periodogram mean
1.012 and median 0.700 (theory ln2 = 0.693); a clustered-but-aperiodic process
inflates a naive iid Rayleigh p-value to "p = 0.44" for an absent period and a
global-median spectral ratio to 111, while the local-median ratio peaks at 21.0
against a theoretical expected max of 20.7. Stated power limit: a 2% periodic
subpopulation gives a spectral ratio of only 4.4 against a ~31 threshold, so a
null spectral result rules out only a large periodic component.

**Two bugs found and fixed during development:**

1. The Rayleigh test was computed coherently over the whole regime while the
   periodogram averaged per day. A clock need not hold phase across days, so the
   two disagreed. Now both are per-day.
2. `JITTER_REPLICATES = 200` made the Bonferroni flag unreachable — an empirical
   p from B replicates cannot go below 1/(B+1) = 0.005, which exceeds
   0.05/16 = 0.0031. Significance now uses the non-saturating standardised score.

**Finding: BTC aggressive orders carry a real execution clock.**

- The spectrum is a **harmonic comb**: every strong line is an exact integer
  multiple of 0.2 Hz (harmonics 1–15 detected), ratios to local continuum of
  24–58 against a 20.7 threshold.
- Per-day Rayleigh z reaches 210 at 1 s and 139 at 5 s, against an iid null of 1
  and **incommensurate controls at 2.2 (1.1 s) and 4.6 (7 s)**.
- Folding arrivals modulo 5 s gives a peak up to **6.7x uniform**, at a stable
  phase of ~0.30 s on most days.

**Ruled out as artifacts:** stronger in exchange time (z=210) than receipt time
(192), so not the collector; survives on single-fill orders only (199), so not
burst aggregation; exchange stamps show no snapping to any coarse grid
(divisible by 10 us / 100 us / 1 ms at 0.1002 / 0.0103 / 0.00106 against random
0.1 / 0.01 / 0.001).

**But it is not one TWAP.** The repeated-clip test finds only 2 of ~158 groups
more regular than uniform at p<0.01 against 1.6 expected by chance, and the
median clip-group CV is 1.94 — clip groups are *more clustered* than Poisson,
not more regular. So the clock is a broad wall-clock-anchored effect across many
participants, not a single algorithm slicing equal clips. It does not, on its
own, identify metaorders.

**Caveat on the significance flag:** the jitter null underestimates variance
(it does not preserve within-day burst structure at every scale), so the
`significant` column flags controls too. The discriminating evidence is the
*magnitude* gap — candidates at z = 139–210 versus controls at 2–5 — which is
why the figure plots candidates and controls together and the diagnostics table
carries `control_median_z`.

---

## 9. Revision 4: Fact 22b, the same clock in the published conventions

Literature search (2026-09-05) found that this topic **is** directly addressed in
finance, which my first pass had missed:

- **Muravyev & Picard (2022)**, *Does trade clustering reduce trading costs?*,
  Financial Management — US equities; activity concentrated in the **first
  100 ms of a second** plus exact one-second spikes.
- **Shynkevich (2026)**, *When the clock strikes*, Applied Economics Letters —
  **spot BTC/ETH**; one-second periodicity, trade count rising in the **first
  and last seconds of the minute**; absent in perpetual futures.
- **The Quarter-Hour Effect**, arXiv:2607.09426 — Binance perpetuals; nested
  1/5/15/60-minute marks, quarter-hour openings ~26% busier.

Important: none of these runs a formal periodicity test. The Quarter-Hour paper
states outright that it uses descriptive visualisation only. So fact22's
Rayleigh / spectral / jitter machinery is *stronger* than the published
standard, not weaker — but its numbers are not in a form anyone can quote
against those papers. `fact22b` closes that gap by re-expressing the same event
times in the three published conventions, and reports an explicit replication
verdict per claim. It adds no new search; fact22 remains the inferential module.

Null band: profiles are computed per UTC day, normalised within the day, then
averaged; the band is the standard error across days. A Poisson band would be
far too narrow given the clustering in fact 19.

### Replication verdicts (normal week, Kraken BTC/USD spot)

| Published claim | Observed | vs baseline | Verdict |
|---|---|---|---|
| Muravyev & Picard: excess in the first 100 ms | 1.06x | +6.3%, 1.5 sigma | **not replicated** |
| Shynkevich: surge in the FIRST second of the minute | 1.65x | +66.6%, 3.4 sigma | **replicated** |
| Shynkevich: surge in the LAST second of the minute | 0.83x | −16.4%, −6.6 sigma | **reversed** |
| Quarter-Hour: quarter-hour openings ~26% busier | 1.30x | +32.4%, 9.0 sigma | replicated *(but see below)* |
| ... top of the hour (minute 0) alone | 2.02x | +106%, 9.9 sigma | **replicated** |
| ... minutes 15, 30, 45 alone | 1.06x | +7.8%, 2.4 sigma | marginal |

Three substantive findings:

1. **The one-second clock replicates, but its phase does not.** Muravyev &
   Picard's US-equity excess sits in the first 100 ms; here the peak is at
   **300–400 ms** (1 ms peak at 355 ms) and the first decile is only 1.06x. The
   natural reading is transit time: colocated US equity participants print
   within 100 ms of a timer firing at :00.000, whereas Kraken spot is reached
   over the public internet, so the same behaviour lands ~300 ms later.
2. **Shynkevich's last-second surge is absent and significantly reversed** on
   this venue-window — second 59 is 16% *below* average at 6.6 sigma. Only the
   first-second half of that claim survives.
3. **The "quarter-hour" effect here is really a top-of-hour effect.** The pooled
   figure of 1.30x is carried almost entirely by minute 0 at 2.02x; minutes 15,
   30 and 45 average only 1.06x. Reporting the pooled number alone would have
   overstated the agreement with arXiv:2607.09426, so the verdict table splits
   the two.

These are one venue and two weeks; none of it contradicts the published work,
which uses different venues, instruments and much longer samples.


---

## 10. Revision 5: the `replenish` module — liquidity refill, resiliency and liquidation capacity

New, self-contained module under `Stylized facts/replenish/`, implementing
`replenish/prompt.md`.  It is a separate study, not a stylized fact: the
question is *given the market state immediately before a liquidation-like
aggressive sell, how quickly and how reliably does usable bid-side liquidity
return, and how does that change under locally stressed conditions.*

### 10.1 What was changed in the shared framework, and why

The prompt forbids a second book reconstruction path, and the cached tapes
could not serve the module: they cover only the two calendar weeks, carry book
state only at the pre-trade instant of an aggressive order, expose one depth
band (10 bps) on the quote tape, and carry no L3 lifecycle events.  So
`sfcore/book.py::process_chunk` was **extended in place** with two optional
output mechanisms, both switched off by zero-length buffers:

1. **Post-shock state sampling.**  Given a sorted list of shock exchange
   timestamps and their `t-` depth, the kernel registers each shock at the
   first coherent packet close whose applied-book exchange clock is *strictly*
   past the shock's own timestamp (that close is `t+`), samples the full
   coherent book state on a 56-point horizon grid from 5 ms to 30 s, records
   the **exact** exchange time at which 5 bps bid depth first regains 50 / 80 /
   90 % of what was removed, and flags the first feed gap and first snapshot
   reset while the shock is live.
2. **A windowed L3 lifecycle tape.**  Inside merged shock windows, every add,
   modify, delete and trade row near the touch is written out, each carrying
   the resting quantity *and the resting tick* before the event — the feed
   sends `qty = 0` on a delete, so without this a cancellation has no size and
   a price-changing amendment is booked at the wrong price.

`sfcore/ingest.py` passes `bk.null_extras()`, so the stylized-facts pass is
bit-identical to before (verified on a 1.2M-row smoke test).  New state slots:
`S_LAST_SNAP_EXCH`, `F_PREV_EXCH`.

### 10.2 Data: 31 of 32 days

`Kraken_bitcoin_l3/2026-07-14.parquet` has a valid `PAR1` header but no
footer — its last 61 MB are zeros — so no row group is addressable and the day
is unrecoverable.  The sample is therefore **31 days, 360,470,205 rows**, in
two contiguous segments (Jul 5–13 and Jul 15–Aug 5), each reconstructed from an
empty book with the first 60 minutes excluded from the shock universe.
Carrying a day-old book across the hole would have left stale levels pinning
the depth window.

### 10.3 Two measurement problems found and fixed before any result was read

**The spread must be measured in ticks, not in bps.**  Kraken's tick is a fixed
0.1 USD, i.e. 0.0150 bps at a 66,900 mid and 0.0163 bps at 61,300, and the book
is exactly one tick wide for 89% of candidate aggressive sells.  The prompt's
`s_t > Q80` therefore lands *inside* the one-tick band: measured in bps, 44% of
the "wide spread" flags were one-tick books that merely happened at a low
price.  The condition is now `spread_ticks > Q80(spread_ticks)`, i.e. wider
than one tick.  Because the variable is discrete an exact 80/20 split is
unattainable — the realised coverage is 10.7%, reported rather than forced.
The same substitution is made inside the continuous stress score.

**Two days fail the framework's own feed-integrity check.**  Aggressor-side
consistency runs at 0.98–0.99 on 29 of the 31 days but 0.904 on 2026-07-05 and
0.856 on 2026-07-06 (both from an earlier collector batch).  Those two days
also carry roughly three times the share of apparently wider-than-one-tick
spreads that any other day shows while their depth is *above* average — a
channel-alignment problem, not a thin market.  A pre-declared gate
(`DATA_QUALITY_MIN_AGREEMENT = 0.95`) drops them from the candidate universe
while still letting them update the book.  Left in, they would have inflated
the stress label on exactly those days.

### 10.4 Module layout

```
replenish/
  rpconfig.py        every parameter, with the reason for each choice
  rpingest.py        segment discovery + the shared streaming loop
  pass1_sample.py    full-sample pass -> trades + quotes tapes
  secgrid.py         one-second exchange-clock grid (vol, returns, OFI, spread)
  stress.py          covariates, thresholds, both labellings, validation
  shocks.py          Shock A / B / A-all selection, censoring, pass-2 windows
  pass2_windows.py   windowed pass -> horizon samples + lifecycle tape
  rpevents.py        one analysable event set, censoring applied
  rpstats.py         day-cluster bootstrap, Kaplan-Meier, exponential fit
  lifecycle.py       atomic liquidity events + fill-vs-cancel attribution
  t1..t6             the six tests
  literature.py      the benchmark registry (provenance-tagged)
  summarize.py       the three written deliverables
  run_replenish.py   entry point
```

### 10.5 Conventions worth knowing before comparing numbers

* All alignment is on the **exchange** clock.  `t-` is the framework's existing
  pre-trade ring lookup; `t+` is defined above.
* `G(tau)` is **never clipped**.  `G > 1` means the band came back deeper than
  it started; `G < 0` means it kept draining.  Both are common.
* Recovery times are **right-censored** at 30 s, at the next shock of the same
  definition, at a feed gap, at a snapshot reset, or at the end of a segment,
  and are reported as Kaplan-Meier survivor functions with the number at risk.
* Depth is **visible** depth.  On this feed the 100-level publication window
  closes between 10 and 20 bps (depth at 50 bps equals depth at 20 bps for 96%
  of aggressive orders), so 5 bps is primary and 10 bps is the robustness band;
  nothing wider is ever a primary number.
* `Q*_90` is solved by bisection on the closed form of the mean fill fraction,
  not picked off a size grid.
* The exponential spread fit is a grid search over `T` with an exact
  least-squares solve for `(s_inf, A)` at each candidate — no starting value,
  no optimiser, nothing that could be nudged toward 6.3 s.
* No literature number enters `literature.py` unless it was read out of a
  paper.  Sources outside `papers/` carry the qualitative claim only, tagged
  `no numeric benchmark extracted`.  Verified in-corpus: Schnaubelt et al.
  (2019) Figure A4 caption gives **T = 6.3 s for Coinbase** (Figure 8a gives
  8.3 s, half-life 5.8 s, for BitFinex, with the spread rising to ~2 bp and
  returning to ~1 bp); Obizhaeva & Wang (2013) Table 1 gives the resilience /
  half-life mapping and a worked calibration at rho = 2.231 per 390-minute day,
  i.e. a ~121-minute half-life, which is a *model parameter*, not a measurement.

### 10.6 What the run found (31 days, 718,171 aggressive orders)

**Stress.** 224,894 candidate seller-initiated aggressive orders after the gate;
10.4% stressed, 60.9% normal, 28.7% intermediate.  Binary and continuous
labellings overlap at a Jaccard index of 0.41, so both are carried everywhere.

**The calendar and news labels do not survive contact with Kraken's own
microstructure.**  Against a whole-sample stressed share of 10.4%: the
"calendar stress" week scores 10.2% (lift 0.98), the "calendar normal" week
7.5% (0.72), the 29-30 Jul whipsaw 12.2% (1.17), 31 Jul 12.4% (1.19), and
3 Aug "thin participation" 9.7% (0.93).  Ranked by stressed share the top days
are 07-07 (23.4%), 07-13 (17.6%), 07-08 (17.1%), 07-29 (16.9%) and 07-20
(14.5%) - only one of which any label names.  30 Jul, half of the "whipsaw"
label, is one of the calmest days in the sample at 4.1%.

**Severity imbalance is large and had to be matched away.**  A stressed Shock A
is 0.91x the BTC size of a normal one but 5.2x the size relative to the depth
it must eat (median Q/D_5bps 0.495 against 0.095), landing in a book with
3.7 BTC inside 5 bps against 25.0 BTC.

**Test 1.**  Median depletion 1.37 BTC, 8.5% of D(t-).  G is reported
unclipped and is unstable in exactly the regime of interest - the stressed
median reaches 6.3 at 30 s purely because its denominator is small - so the
bounded companion D(tau)/D(t-) is carried alongside and is the one quoted.
Matched on absolute shock size, the stressed band holds **0.49x** the normal
band's depth five seconds out.

**Test 2.**  Median T50 is 0.33 s normal and 0.05 s stressed.  The stressed
figure is *not* evidence of healthier liquidity: T_k normalises by a depletion
that is itself tiny in a thin book.  Stressed shocks are also censored fast -
60% by the next same-side shock, median observable window 4.2 s against 30 s -
and that censoring is not independent of the outcome, so the curves are the
recovery distribution conditional on no second hit.  Both caveats are stated in
the summary rather than left for the reader to find.

**Test 3 (the desk-facing number).**  Q*_90 within 5 bps: normal 10.7 BTC at
1 s, 13.9 at 5 s, 12.6 at 30 s, against a pre-shock 12.4; stressed 0.9, 4.3 and
5.5 against a pre-shock 2.3.  A twelve-fold regime gap one second out.

**Test 4.**  The fill matcher places 98.2% of in-band traded quantity onto a
passive removal, and zero price-changing amendments occur (Kraken repricing is
cancel-and-resubmit).  In the five seconds *before* a stressed shock,
cancellations already exceed additions - the stressed book is being withdrawn
as the order arrives, the mirror image of the pre-trade liquidity *improvement*
that Schnaubelt et al. and Gomber et al. document ahead of voluntary large
trades.

**Test 5.**  Of the bid quantity posted inside 5 bps in the first second after
a shock, only 28.5% is still resting one second later in normal states and
9.6% in stressed ones; 71.2% and 88.2% respectively are cancelled.  Returned
depth is largely not hittable depth.

**Test 6 (the direct replication).**  All-direction top-1% trades, one-second
grid: T = 4.59 s (half-life 3.18 s, R2 = 0.93) against Schnaubelt et al.'s
6.3 s for Coinbase - 0.73x, broadly similar, with nothing in the fit aimed at
it.  Two findings the paper's resolution cannot show: on the feed's own 5 ms
grid the constant is 0.43 s, an order of magnitude faster; and the fitted
constant describes only the first phase - the averaged spread does not return
within 10% of its pre-event baseline until about 68 s.

**Net reading.**  The regime effect is a *level and durability* problem, not a
speed problem.  Relative refill is fast in both regimes and faster under
stress; the level it returns to differs by a factor of twelve, and what returns
is three times less likely to still be there a second later.

### 10.7 Revision: controls on the "stressed refills faster" result

The first run reported stressed T50 of 0.05 s against 0.33 s normal, and
explained it as a lower absolute bar ("a thin book loses little in absolute
terms").  **That explanation was wrong.**  `replenish/controls.py` was added to
test it and three alternatives; the module now runs as a seventh test.

* **Control 1 - the bar is not lower.**  Shock A is selected on absolute BTC
  size, and an order of a given size removes about the same quantity whatever
  the book looks like: median L is 1.432 BTC normal against 1.333 BTC
  stressed.  Only L/D(t-) differs (6.7% against 17.4%).
* **Control 2 - it is mostly regression to the mean, and the effect is large.**
  The stress label fires partly on D_5bps below its 20th percentile, i.e. on a
  depth trough.  A placebo over candidate sells that were *not* shocks finds
  depth at stressed-labelled timestamps rising **+56% over thirty seconds with
  no shock in it at all**, against -0% at normal-labelled ones.  With a Shock A
  in it the stressed figure is +82%, so the shock contributes roughly a third
  of the apparent recovery and the conditioning contributes the rest.  Measured
  on the quote tape's 10 bps band, which is the conservative direction.
* **Control 3 - informative censoring matters in the tail, not the median.**
  Dropping the next-shock rule leaves the medians almost unchanged (normal
  0.330 -> 0.476 s, stressed 0.052 -> 0.053 s) but roughly doubles
  P(T50 > 5 s) in both regimes (14.0% -> 20.3% and 4.8% -> 11.4%).  The
  specified curves are the optimistic branch.
* **Control 4 - on an un-normalised clock the ranking is the expected one.**
  Share of shocks whose 5 bps bid depth reaches a fixed level within 30 s:
  2 BTC 91% vs 89%, 5 BTC 89% vs 78%, 10 BTC 82% vs 67%, 20 BTC **71% vs 51%**,
  with the normal book reaching it immediately and the stressed one taking a
  median 1.19 s at the 20 BTC level.

Consequence for reading the rest of the module: every quantity normalised by
pre-shock depth - G(tau), D(tau)/D(t-), all three T_k - is biased in the
stressed regime's favour by Control 2, and the summary now says so wherever
those numbers appear.  The absolute-level results (Test 3's Q*_90 and
Control 4) carry no such caveat.

### 10.8 Revision: Control 5, and what actually drives the stressed depth ratio

Question raised on review: why does stressed D(tau)/D(t-) climb past 2 by 30 s,
when a stressed book should sit *below* its pre-trade level for longer?  Five
mechanisms were tested; two of the three I had been treating as live caveats
turn out not to matter, and the real answer needed a counterfactual.

**Levels, not ratios.**  Median visible bid depth within 5 bps, BTC:

|          | D(t-) | D(+1 s) | D(+30 s) |
|----------|-------|---------|----------|
| normal   | 25.3  | 24.3    | 23.8     |
| stressed | 4.1   | 4.5     | 18.8     |

The unconditional median over all candidate sells is 15.9 BTC and over
normal-labelled ones 21.1 BTC.  So the stressed ratio of 2.3 is a climb back to
roughly the all-sample median, still *below* a normal book - the two regimes
converge on the same level from opposite sides, normal drifting down from above
it and stressed rising from below.  The ratio is large only because the stress
label picked its denominator at a trough.

**Ruled out - the travelling band.**  The 5 bps band moves with the mid, and in
stress the mid travels a median 4.9 bps in 30 s, about the band's own width.
That looked like a live confound and is not one: splitting stressed shocks at
30 s into terciles of the mid move gives median ratios of 2.69 / 2.01 / 2.88
for mid-fell / flat / mid-rose, and corr(mid move, ratio) = +0.003.  The caveat
in the Test 1 text has been replaced with this measurement.

**Ruled out - survivor selection.**  The horizon path is an unbalanced panel
(497 -> 293 normal, 167 -> 66 stressed by 30 s), but the balanced panel gives
nearly the same curve (stressed at 5 s: 2.09 balanced against 1.89 unbalanced).

**The real answer - Control 5, a counterfactual matched on starting depth.**
Control 2's placebo was not yet the right comparison: shocked and unshocked
moments do not start from the same depth even inside one label, because a
1.7 BTC sell needs a book to consume.  Matching both arms inside quintiles of
D(t-) and measuring them identically off the pre-trade tape gives an *excess
refill* = shocked ratio / unshocked ratio:

| regime   | 1 s  | 5 s  | 10 s | 30 s |
|----------|------|------|------|------|
| normal   | 0.76 | 0.79 | 0.92 | 0.82 |
| stressed | 0.68 | 0.82 | 0.60 | 0.98 |

Below one at every horizon in both regimes: the shock does leave the band 8-40%
shallower than it would otherwise have been.  That effect is entirely invisible
in the raw ratio.  Two limits stated in the output: the regime *ordering* of the
excess is not resolvable at these sample sizes (49-164 shocked events per
horizon under stress, and the 30 s row reverses the 10 s row), and the matched
starting depths under stress are 10-23 BTC rather than 4 BTC, because within
the stressed label the shocks that actually occur sit in the deeper part of the
stressed depth distribution.

New outputs: `control5_depth_matched_counterfactual.csv`,
`controls_counterfactual.png`, and a level table at the head of Test 1.

---

## 11. Revision 6: two Santa Fe validation topics (facts 21 and 23)

The Santa Fe zero-intelligence validation programme studies four output
observables.  Topics (i) spread and (iv) response function were already covered
by facts 6 and 9; this revision adds the other two.

### 11.1 Kernel change: the first gap

The first gap - the tick distance between the best and second-best quote on a
side - was not derivable from any existing tape.  `sfcore/book.py` gained two
**additive** outputs, so every pre-existing fact is bit-identical (verified by
md5 on three comparison tables across the re-run):

* `bid_tick2` / `ask_tick2` on the quote tape, emitted on the rows that were
  already being emitted.  The `changed` condition was deliberately **not**
  widened to include second-level moves: doing so would have changed which rows
  the quote tape carries and silently altered facts 8, 13 and every event-time
  horizon.
* A time-weighted accumulator (`acc_gap_stats`, `acc_gap_hist`, 3 rows: bid
  gap, ask gap, spread, all in ticks) over **every coherent packet**.  This is
  the exact mean, and it is what the headline ratio uses; the quote tape only
  sees top-of-book changes and would miss second-level moves entirely.

New config: `GAP_HIST_BINS = 64`.  The replenish module's two passes were wired
through the same signature change.

### 11.2 Fact 21 - first gap relative to the spread (Santa Fe topic ii)

| weighting | mean first gap | mean spread | ratio |
|---|---|---|---|
| time-weighted, normal | 11.22 ticks | 1.83 ticks | **6.14** |
| event-weighted, normal | 14.07 ticks | 9.97 ticks | **1.41** |
| time-weighted, stress | 10.04 ticks | 2.05 ticks | **4.90** |
| event-weighted, stress | - | - | **1.23** |

The two weightings disagree by a factor of four, and the reason is entirely in
the denominator: the spread's mean moves 5.5x between weightings (1.83 -> 9.97
ticks) while the gap's moves 1.2x.  This is the same phenomenon the earlier
work established - the book is one tick wide 97.6% of the *time* but only 80.2%
of *updates*, both figures reproduced exactly by the new accumulator as an
independent cross-check.  **The gap is far more stable across weightings than
the spread is**, which makes it the better calibration target of the two.

No numeric Santa Fe target is asserted: the model paper is not in the corpus.

### 11.3 Fact 23 - volatility and signature plot (Santa Fe topic iii)

D(tau) = Var[m(t+tau) - m(t)] / tau, on the same 100 ms daily grid facts 11 and
18 use.

**The headline result is that this market's signature plot runs backwards.**
The textbook equity picture has bid-ask bounce elevating D at short lag and
falling to a plateau.  Here D *rises* monotonically, from 0.48 of the plateau at
100 ms to 1.0 near two minutes.

The cause is the tick.  Bounce needs a tick coarse relative to volatility;
Kraken's 0.1 USD tick is 0.0154 bps against a one-second volatility of 0.37 bps,
about 24 ticks, so there is essentially no bounce.  What remains is persistence:
fact 18 measures H = 0.562, and D = sigma^2/tau ~ tau^(2H-1) rises for any
H > 0.5.  The short-lag shape is therefore a signature of order-flow
persistence (facts 10 and 11), not of quote discreteness.

| | plateau (bps/sqrt(s)) | D(short)/plateau | diffusive from | sigma(1 s) | sigma(60 s) |
|---|---|---|---|---|---|
| normal | 0.492 | 0.50 | 38.5 s | 0.372 bps | 3.64 bps |
| stress | 0.516 | 0.47 | 25.5 s | 0.384 bps | 3.87 bps |

An initial draft of this module asserted the bid-ask-bounce mechanism in its
docstring and figure captions.  The measurement contradicted it and the text was
corrected; the wrong version never left the working tree.

**Simulator consequence.**  A zero-intelligence book with Poisson flow gives
H = 0.5 and a flat D.  Reproducing the plateau but flattening the rise would
mean no persistence in the simulated order flow, and would make sub-second
execution look more predictable than it is.
