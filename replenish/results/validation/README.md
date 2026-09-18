# Validation: the headline figures under single-condition stress labels

The binary stress rule is a vote of three conditions, one of which is low visible depth. If depth is already in the label, is the depth result endogenous? These four labellings of the **same** shocks answer that. `volatility_only` and `spread_only` never look at depth.

Thresholds are the composite rule's own, taken over 224,894 candidate seller-initiated aggressive orders across the whole sample: sigma > 0.744 bps, spread > 1 tick, depth < 4.63 BTC.

Each subdirectory holds `figures/t3_capacity_A.png`, `figures/t4_decomposition_A.png`, `figures/t5_new_liquidity_A.png`, `figures/t6_spread_recovery_A_all.png` and `figures/t6_spread_recovery_A.png`, plus the tables behind them.

A note on the two spread figures. `A_all` is the all-directions version the Schnaubelt comparison uses, and half its events are buyer-initiated - but the stress label's depth condition reads **bid**-side depth throughout, which is the wrong side for a buy. That matters most in the `depth_only` sleeve. `t6_spread_recovery_A` is seller-initiated only and carries no such asymmetry; use it for any regime claim about spreads.

## Headline numbers

| labelling | n normal / stressed | median D(t-) stressed / normal | Q*_90(1 s) stressed / normal | P_rest(1 s) stressed / normal | spread T (s) normal / stressed |
|---|---|---|---|---|---|
| baseline_2of3 | 497 / 167 | 0.16 | 0.083 | 0.34 | 1.66 / 5.12 |
| volatility_only | 746 / 353 | 0.78 | 0.400 | 0.64 | 3.19 / 6.16 |
| spread_only | 860 / 239 | 0.95 | 0.633 | 0.81 | 4.04 / 4.66 |
| depth_only | 890 / 209 | 0.13 | 0.132 | 0.46 | 4.29 / 4.74 |

**How to read it.** A ratio below one means the stressed arm is worse. The `D_minus_ratio` column says how much each label pre-sorts on depth before any outcome is measured: `depth_only` sorts on it by construction, `volatility_only` and `spread_only` do not.
