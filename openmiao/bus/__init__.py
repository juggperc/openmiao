"""Message bus module for decoupled channel-agent communication."""

from openmiao.bus.events import InboundMessage, OutboundMessage
from openmiao.bus.queue import MessageBus

__all__ = ["MessageBus", "InboundMessage", "OutboundMessage"]
