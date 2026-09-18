"""Press Run: compare published proxies using cached rows, without book rebuild."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
from sffacts.fact_meta_compare import run_comparison

if __name__ == "__main__":
    _, output = run_comparison(config)
    print(f"Results: {output / 'README.md'}")
