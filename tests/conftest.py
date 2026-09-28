import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Ensure project root is importable without editable install
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from exchange import Exchange  # noqa: E402


@pytest.fixture
def exchange():
    """Default exchange fixture with 1.0 tick/lot grid for clean price testing."""
    return Exchange(0, MagicMock(), tick_size=1.0, lot_size=1.0)
