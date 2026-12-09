"""Tests run against frozen settings in tests/fixtures, so editing your own watcher/config files never breaks them."""
import os
from pathlib import Path

_FIX = Path(__file__).resolve().parent / "fixtures"
os.environ.setdefault("WATCHER_CONFIG", str(_FIX / "watcher.yaml"))
os.environ.setdefault("PLACES_PATH", str(_FIX / "places.yaml"))
os.environ.setdefault("COMPANY_SIZES_PATH", str(_FIX / "company-size.csv"))
os.environ.setdefault("ACTIVE_BOARDS_PATH", str(_FIX / "active-boards.csv"))
os.environ.setdefault("BOARDS_DIR", str(_FIX / "boards"))
os.environ.setdefault("WATCHER_URL", "https://watcher.example.test")
os.environ.setdefault("LANES_PATH", str(_FIX / "lanes.yaml"))
