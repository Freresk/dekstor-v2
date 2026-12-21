"""Loguru configuration with rotation and stdlib bridging."""

from __future__ import annotations

import logging
import sys

from ..constants import APP_NAME, logs_dir


class _InterceptHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            from loguru import logger

            level = logger.level(record.levelname).name
        except Exception:
            level = record.levelno
        logger.opt(depth=6, exception=record.exc_info).log(level, record.getMessage())


def setup_logging(level: str = "INFO") -> None:
    from loguru import logger

    directory = logs_dir()
    directory.mkdir(parents=True, exist_ok=True)
    logger.remove()
    # A windowed PyInstaller build has no console: sys.stderr is None.
    if sys.stderr is not None:
        logger.add(
            sys.stderr,
            level=level,
            colorize=True,
            format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}",
            enqueue=False,
        )
    logger.add(
        directory / "dekstor.log",
        level=level,
        rotation="10 MB",
        retention=5,
        compression="zip",
        # enqueue=True uses a multiprocessing pipe; on locked-down Windows
        # environments that can be denied. Loguru's handler lock is enough.
        enqueue=False,
        encoding="utf-8",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{line} | {message}",
        backtrace=True,
        diagnose=False,
    )
    logging.basicConfig(handlers=[_InterceptHandler()], level=level, force=True)
    for name in ("httpx", "httpcore", "apscheduler", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logger.info("{} logging started: {}", APP_NAME, directory / "dekstor.log")
