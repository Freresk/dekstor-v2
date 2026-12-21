"""Application discovery and launch."""

from .manager import AppManager, AppNotFoundError, AppLaunchError

__all__ = ["AppManager", "AppNotFoundError", "AppLaunchError"]
