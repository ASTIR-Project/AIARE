"""Only the verified probe bootstrap may collect this suite."""
import sys

if "recorder" not in sys.modules or "guards" not in sys.modules:
    raise RuntimeError("Use container/run-offline.sh. Native collection is disabled.")

import pytest
import recorder


@pytest.fixture(autouse=True)
def clean_ledger():
    recorder.validate()
    yield
    recorder.validate()
