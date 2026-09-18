"""Does splicing flush rows change the reconstruction?

Runs Kraken BTC 2026-08-04 (warmup) + 2026-08-05 twice - once with the 1 s
flush splices, once with none at all - and compares the kernel's own quote tape
and its end-of-run book state.  If the flush row is genuinely inert, the two
quote tapes must be identical row for row.
"""
import sys, dataclasses, time
import numpy as np

SRC = r"C:\Users\kai\liukh\CALM\Stylized facts\0917_vol_shape_trade\src"
sys.path.insert(0, SRC)
import vsconfig as C
import krpass

ds = dataclasses.replace(C.BY_KEY["kraken_btc"],
                         dates=("2026-08-05",),
                         files=("Kraken_btc_2026-08-05.parquet",))

with_flush = krpass.run(ds)

# Disable the splice by moving the sampling grid far beyond any real timestamp.
orig = C.SHAPE_SAMPLE_S
C.SHAPE_SAMPLE_S = 1e9          # one sampling instant every ~31 years
krpass.C.SHAPE_SAMPLE_S = 1e9
no_flush = krpass.run(ds)
C.SHAPE_SAMPLE_S = orig
krpass.C.SHAPE_SAMPLE_S = orig

a, b = with_flush["quotes"], no_flush["quotes"]
print("flush rows spliced :", with_flush["audit"]["flush_rows"],
      "|", no_flush["audit"]["flush_rows"])
print("quote rows         :", a["exch_ns"].size, "vs", b["exch_ns"].size)
same = a["exch_ns"].size == b["exch_ns"].size
if same:
    for col in ("exch_ns", "recv_ns", "bid", "ask"):
        eq = bool(np.array_equal(a[col], b[col]))
        print(f"  {col:9s} identical: {eq}")
        same &= eq
print("QUOTE TAPES IDENTICAL:", same)

for key in ("kernel_packets", "kernel_rows", "kernel_crossed_packets",
            "kernel_repairs", "kernel_evicted", "kernel_orphan_deletes",
            "kernel_snapshot_blocks", "kernel_bad_rows"):
    x, y = with_flush["audit"][key], no_flush["audit"][key]
    print(f"  {key:26s} flush={x:>12,}  none={y:>12,}  {'OK' if x == y else 'DIFF'}")
