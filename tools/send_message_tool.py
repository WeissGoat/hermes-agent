"""Compatibility import for cloud skills written before gateway.outbound.send."""

from gateway.outbound.send import send_message_tool

__all__ = ["send_message_tool"]
