from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "*.debug=false")


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("DEKSTOR_DATA_DIR", str(data))
    monkeypatch.setenv("DEKSTOR_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DEKSTOR_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("DEKSTOR_PICTURES_DIR", str(tmp_path / "pics"))
    data.mkdir(parents=True, exist_ok=True)
    yield data
