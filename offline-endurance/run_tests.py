import os
import sys
from pathlib import Path
deps = Path(__file__).resolve().parent / ".deps"
if deps.exists(): sys.path.insert(0, str(deps))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
raise SystemExit(pytest.main(["-q", "tests"]))
