"""User-configured local data connectors (news, weather, mail, Steam)."""

from .digest import ConnectorService, email_secret_name

__all__ = ["ConnectorService", "email_secret_name"]
