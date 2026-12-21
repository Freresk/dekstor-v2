"""Apply the options selected in the Windows installer exactly once."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def _defaults_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "setup-defaults.json"
    return Path(__file__).resolve().parents[3] / "setup-defaults.json"


def apply_setup_defaults(config_store: Any) -> bool:
    """Merge installer choices into a fresh config, then remove the handoff file.

    The installer only writes this file when no config.json exists, so an
    upgrade never overwrites the user's own settings.
    """
    path = _defaults_path()
    if not path.is_file():
        return False
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("setup-defaults.json must contain an object")
        config = config_store.config.merged_with(raw)
        config_store.save(config)
        path.unlink(missing_ok=True)
        log.info("Applied installer defaults from %s", path)
        return True
    except Exception:
        log.exception("Could not apply installer defaults from %s", path)
        return False
