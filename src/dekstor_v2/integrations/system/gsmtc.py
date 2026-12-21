"""Windows Global System Media Transport Controls bridge.

GSMTC is exposed through WinRT.  Python 3.15 has no reliable WinRT wheel, so a
small PowerShell helper is used instead; it returns the current session as JSON
and can send play/pause/next/previous commands.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from importlib import resources
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)
CREATE_NO_WINDOW = 0x08000000


class GSMTCService:
    def __init__(self) -> None:
        self._script: Path | None = None

    def _script_path(self) -> Path | None:
        if self._script is not None:
            return self._script
        try:
            target = resources.files("dekstor_v2").joinpath("resources/gsmtc.ps1")
            # importlib.resources returns a Traversable; in a normal install
            # and in PyInstaller it points at a real file.
            path = Path(str(target))
            if path.is_file():
                self._script = path
                return path
        except Exception:
            log.debug("GSMTC resource lookup failed", exc_info=True)
        return None

    def _run(self, action: str) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"available": False}
        script = self._script_path()
        if script is None:
            return {"available": False}
        try:
            result = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                    "-Action",
                    action,
                ],
                capture_output=True,
                timeout=8,
                creationflags=CREATE_NO_WINDOW,
            )
            text = (result.stdout or b"").decode("utf-8-sig", errors="replace").strip()
            # PowerShell may print CLIXML noise before the final JSON line.
            for line in reversed(text.splitlines()):
                line = line.strip()
                if line.startswith("{"):
                    value = json.loads(line)
                    if isinstance(value, dict):
                        return value
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            log.debug("GSMTC %s failed: %s", action, exc)
        return {"available": False}

    def status(self) -> dict[str, Any]:
        return self._run("status")

    def action(self, action: str) -> dict[str, Any]:
        mapped = {
            "play": "play",
            "pause": "pause",
            "playpause": "playpause",
            "play_pause": "playpause",
            "next": "next",
            "previous": "previous",
        }.get(action, "status")
        return self._run(mapped)
