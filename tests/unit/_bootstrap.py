"""Import the plugin as an importable package for unit tests.

AstrBot loads ``main.py`` under ``data.plugins.<name>.main``, so the repository
root has no ``__init__.py``. Tests still need relative imports to resolve, so we
register the directory as a synthetic package.
"""

from __future__ import annotations

import os
import sys
import tempfile
import types
from pathlib import Path

PACKAGE = "plugin_under_test"


def install() -> Path:
    """Register the plugin root as ``plugin_under_test`` and return it."""
    # Keep AstrBot's default config out of the repository when tests import it.
    os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="astrbot-test-root-"))
    root = Path(__file__).resolve().parents[2]
    if PACKAGE not in sys.modules:
        module = types.ModuleType(PACKAGE)
        module.__path__ = [str(root)]  # type: ignore[attr-defined]
        sys.modules[PACKAGE] = module
    return root
