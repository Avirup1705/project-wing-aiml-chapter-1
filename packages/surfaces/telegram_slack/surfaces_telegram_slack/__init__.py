"""Telegram and Slack surface adapter package."""

from surfaces_telegram_slack.adapter import (
    CallbackCapableAdapter,
    ChatSurfaceAdapter,
    SlackAdapter,
    TelegramAdapter,
)
from surfaces_telegram_slack.adapter_registry import ADAPTERS, get_adapter

__all__ = [
    "CallbackCapableAdapter",
    "ChatSurfaceAdapter",
    "SlackAdapter",
    "TelegramAdapter",
    "ADAPTERS",
    "get_adapter",
]
