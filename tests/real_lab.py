"""The one gate through which a test may reach a real ratings laboratory.

Both ``CKS_REAL_LAB_TESTS=1`` and ``CFB_LAB_LOCAL_ROOT`` must be set. A path alone
or the flag alone does nothing, and there is no default path. ``ROOT`` is fixed at
import, before any test module can load ``.env``.
"""

from __future__ import annotations

import os
from pathlib import Path

_root = os.environ.get("CFB_LAB_LOCAL_ROOT")
ROOT: Path | None = (
    Path(_root).expanduser()
    if _root and os.environ.get("CKS_REAL_LAB_TESTS") == "1"
    else None
)
