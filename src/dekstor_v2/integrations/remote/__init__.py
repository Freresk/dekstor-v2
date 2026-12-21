"""Remote-control transports.

The first transport is a VK community bot over Bots Long Poll API.  Remote
commands go through the same guarded command pipeline as local commands; the
transport only handles pairing, allowlisting, delivery and confirmations.
"""

from .vk import RemoteCommand, RemoteReply, VKApiError, VKClient, VKRemoteService

__all__ = ["RemoteCommand", "RemoteReply", "VKApiError", "VKClient", "VKRemoteService"]
