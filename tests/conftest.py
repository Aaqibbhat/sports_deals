import os
import tempfile
from pathlib import Path

_DATA = Path(tempfile.mkdtemp(prefix="sports-deals-tests-"))
os.environ["SPORTS_DEALS_DATA"] = str(_DATA)
os.environ.setdefault("SPORTS_DEALS_SECRET", "test-secret")
os.environ.setdefault("SPORTS_DEALS_ADMIN_PASSWORD", "changeme")
