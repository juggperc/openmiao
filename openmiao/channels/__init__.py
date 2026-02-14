"""Chat channels module with plugin architecture."""

from openmiao.channels.base import BaseChannel
from openmiao.channels.manager import ChannelManager

__all__ = ["BaseChannel", "ChannelManager"]
