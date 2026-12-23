"""Communication channels package (Serial COM, TCP/UDP, Named Pipes, USB HID)."""

from .base import BaseChannel, ChannelStatus
from .manager import ChannelManager
from .serial_channel import list_available_ports

__all__ = ["BaseChannel", "ChannelStatus", "ChannelManager", "list_available_ports"]
