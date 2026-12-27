"""Global pytest configuration.

Ensures tests default to local storage backend so they don't accidentally
hit R2/cloud storage during unit testing. Tests that explicitly need cloud
storage should set CFB_STORAGE_BACKEND in their own fixture.

Without the opt-in in ``tests/real_lab.py``, the process also loses every way of
naming a research laboratory: ``HOME`` moves to a temporary directory, and the
laboratory settings are set empty so that ``.env`` cannot refill them.
"""

import os
import tempfile

# First, so that the opt-in is read before anything can load ``.env``.
from tests import real_lab

# Default to local storage for all tests. Individual tests that need cloud
# (e.g., test_storage_entity_api cloud integration) can override this.
os.environ.setdefault("CFB_STORAGE_BACKEND", "local")

if real_lab.ROOT is None:
    # Held for the life of the process; removed at exit.
    _HOME = tempfile.TemporaryDirectory(prefix="cks-test-home-")
    os.environ["HOME"] = _HOME.name
    for _name in ("CFB_LAB_LOCAL_ROOT", "CFB_MODEL_DATA_ROOT"):
        os.environ[_name] = ""
    for _prefix in ("CFB_R2_LAB_", "CFB_R2_LAB_SOURCE_"):
        for _name in ("BUCKET", "ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY", "ENDPOINT"):
            os.environ[_prefix + _name] = ""
