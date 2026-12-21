"""Entry point for ``python -m dekstor_v2`` and PyInstaller.

When PyInstaller executes this file as a script, ``__package__`` is empty and
relative imports fail; the absolute fallback keeps the packaged build working.
"""

if __package__:
    from .app import main
else:  # pragma: no cover - exercised by the frozen executable
    from dekstor_v2.app import main

if __name__ == "__main__":
    raise SystemExit(main())
