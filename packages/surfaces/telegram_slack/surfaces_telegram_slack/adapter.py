"""Telegram and Slack chat surface adapters.

Owner: A1

These adapters implement the ``ChatSurfaceAdapter`` protocol and convert raw
platform-specific webhook payloads into the normalized dictionaries consumed by
``DefaultEventNormalizer`` (packages/gateway/gateway/normalizer.py), which in
turn produces a ``RequestEnvelope`` (packages/contracts/contracts/models.py).

Inbound dict keys expected by DefaultEventNormalizer
-----------------------------------------------------
- surface_type   : str  – "telegram" | "slack"
- external_user_id : str
- text           : str  – raw message text
- client_id      : str  – required by SurfaceContext
- channel_id     : str | None
- is_interactive : bool
- supports_markdown : bool
- command        : str | None  – optional detected bot command (Telegram only)
- challenge      : str | None  – Slack URL-verification token (special case)
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Protocol

from contracts.models import Response

# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------


class ChatSurfaceAdapter(Protocol):
    """Protocol for surface adapters converting external chat payloads to pipeline events."""

    def parse_inbound(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Normalize raw platform payload into standard surface input dict."""
        ...

    def format_outbound(self, response: Response) -> Dict[str, Any]:
        """Convert standard pipeline Response into surface-specific payload."""
        ...


class CallbackCapableAdapter(Protocol):
    """Protocol for adapters that can parse interactive callback payloads (e.g., button clicks)."""

    def parse_callback(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Parse a platform-specific callback payload into a normalized approval decision dict."""
        ...


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------

#: Bot commands recognised as first-class actions in Telegram.
_TELEGRAM_COMMANDS: frozenset[str] = frozenset({"/start", "/reset"})


def _extract_telegram_command(text: str) -> Optional[str]:
    """Return the leading bot command token if *text* starts with '/', else None.

    Examples
    --------
    >>> _extract_telegram_command("/start")
    '/start'
    >>> _extract_telegram_command("/reset do it now")
    '/reset'
    >>> _extract_telegram_command("hello")
    None
    """
    if not text.startswith("/"):
        return None
    # Command ends at the first whitespace or '@' (e.g. "/start@mybot").
    token = text.split()[0].split("@")[0]
    return token


class TelegramAdapter:
    """Functional adapter for Telegram Bot API webhook payloads.

    Converts an incoming ``Update`` JSON object into the normalized dict
    expected by ``DefaultEventNormalizer``.  Handles missing/malformed fields
    gracefully by falling back to safe placeholder values.
    """

    #: Telegram does not render Markdown in most chat types by default;
    #: set to False so the gateway passes plain-text responses.
    SUPPORTS_MARKDOWN: bool = False

    def parse_inbound(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Parse a Telegram ``Update`` dict into a normalizer-compatible dict.

        Telegram sends either a full ``Update`` object (with a ``"message"``
        key) or, in some legacy integrations, a bare ``message`` dict.  Both
        shapes are handled.

        Supported Telegram update types
        --------------------------------
        - ``message``         – standard text messages and bot commands.

        Detected bot commands
        ---------------------
        ``/start`` and ``/reset`` are extracted into the ``"command"`` key so
        that downstream persona logic can react without string-matching.
        """
        # Telegram wraps the message in an ``Update`` envelope.
        msg: Dict[str, Any] = payload.get("message", payload)

        user_info: Dict[str, Any] = msg.get("from", {})
        chat_info: Dict[str, Any] = msg.get("chat", {})
        text: str = msg.get("text", "")

        command: Optional[str] = _extract_telegram_command(text)

        return {
            "surface_type": "telegram",
            "external_user_id": str(user_info.get("id", "telegram-user")),
            "text": text,
            "client_id": "telegram-bot-gateway",
            "channel_id": str(chat_info.get("id", "chat-001")),
            "is_interactive": True,
            "supports_markdown": self.SUPPORTS_MARKDOWN,
            # Optional enrichment consumed by downstream modules.
            "command": command,
            "raw_update": payload,
        }

    def format_outbound(self, response: Response) -> Dict[str, Any]:
        """Format a pipeline ``Response`` into a Telegram ``sendMessage`` payload.

        Telegram does not render Markdown by default (``supports_markdown`` is
        ``False``), so ``parse_mode`` is omitted and the routing explanation is
        prepended as plain text.
        """
        if response.status == "pending_approval" and response.pending_approval is not None:
            return {
                "method": "sendMessage",
                "text": f"{response.routing_explanation}\n\n⚠️ Action requires approval:\n{response.pending_approval.reason}\n\nTool: {response.pending_approval.action.tool_name}\nRisk: {response.pending_approval.risk_level}",
                "parse_mode": None,
                "reply_markup": {
                    "inline_keyboard": [
                        [
                            {"text": "✅ Approve", "callback_data": f"appr:{response.pending_approval.request_id}:approve"},
                            {"text": "❌ Deny", "callback_data": f"appr:{response.pending_approval.request_id}:deny"},
                        ]
                    ]
                },
            }

        text = f"{response.routing_explanation}\n\n{response.reply_text}"
        return {
            "method": "sendMessage",
            "text": text,
            "parse_mode": None,
        }

    def parse_callback(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Parse Telegram callback_query payload into normalized approval decision."""
        callback_query = payload.get("callback_query")
        if not callback_query or not isinstance(callback_query, dict):
            return {"error": "Missing or invalid callback_query"}

        data = callback_query.get("data", "")
        parts = data.split(":")
        if len(parts) != 3 or parts[0] != "appr":
            return {"error": f"Malformed callback data: {data}"}

        request_id = parts[1]
        decision = parts[2]
        if decision not in ("approve", "deny"):
            return {"error": f"Unknown decision: {decision}"}

        if not request_id:
            return {"error": "Empty request_id in callback data"}

        sender = callback_query.get("from", {})
        return {
            "request_id": request_id,
            "decision": decision,
            "approved": decision == "approve",
            "user_id": str(sender.get("id", "telegram-user")),
            "surface": "telegram",
        }


# ---------------------------------------------------------------------------
# Slack
# ---------------------------------------------------------------------------


class SlackAdapter:
    """Functional adapter for Slack Events API webhook payloads.

    Handles two distinct payload shapes:

    1. **URL verification** – Slack sends a ``{"type": "url_verification",
       "challenge": "<token>"}`` payload when a new webhook endpoint is
       registered.  The adapter returns a minimal dict containing the
       ``"challenge"`` value; callers *must* echo this back to Slack verbatim.

    2. **Event callbacks** – standard ``{"type": "event_callback", "event":
       {...}}`` envelopes containing message or mention events.
    """

    #: Slack's web client renders mrkdwn natively.
    SUPPORTS_MARKDOWN: bool = True

    def parse_inbound(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Parse a Slack Events API payload into a normalizer-compatible dict.

        URL verification
        ----------------
        If ``payload`` contains a ``"challenge"`` key (Slack URL verification
        handshake), a minimal dict is returned immediately with the challenge
        token preserved.  The gateway layer is responsible for returning this
        challenge in a ``200 OK`` response to Slack.

        Message events
        ---------------
        Mention events and plain message events are normalised the same way;
        the ``"text"`` field contains the raw message content including any
        ``<@BOTID>`` mention prefix.
        """
        # ── 1. Slack URL verification challenge ──────────────────────────────
        if "challenge" in payload:
            return {
                "surface_type": "slack",
                "challenge": payload["challenge"],
                # Provide required normalizer keys with neutral defaults so
                # any downstream code that inspects the dict doesn't crash.
                "external_user_id": "slack-verification",
                "text": "",
                "client_id": "slack-bot-gateway",
                "channel_id": None,
                "is_interactive": False,
                "supports_markdown": self.SUPPORTS_MARKDOWN,
            }

        # ── 2. Normal event callback ──────────────────────────────────────────
        event: Dict[str, Any] = payload.get("event", payload)

        return {
            "surface_type": "slack",
            "external_user_id": str(event.get("user", "slack-user")),
            "text": str(event.get("text", "")),
            "client_id": "slack-bot-gateway",
            "channel_id": str(event.get("channel", "C001")),
            "is_interactive": True,
            "supports_markdown": self.SUPPORTS_MARKDOWN,
            "raw_event": payload,
        }

    def format_outbound(self, response: Response) -> Dict[str, Any]:
        """Format a pipeline ``Response`` into a Slack Block Kit message payload.

        Slack supports ``mrkdwn`` natively (``supports_markdown`` is ``True``),
        so the routing explanation is rendered as bold mrkdwn and the reply
        body is placed in a section block.
        """
        if response.status == "pending_approval" and response.pending_approval is not None:
            request_id = response.pending_approval.request_id
            return {
                "text": f"Action requires approval: {response.pending_approval.reason}",
                "blocks": [
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": f"*{response.routing_explanation}*"}],
                    },
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": f"⚠️ *Action requires approval*\n{response.pending_approval.reason}\n\n*Tool:* `{response.pending_approval.action.tool_name}`\n*Risk:* {response.pending_approval.risk_level}",
                        },
                    },
                    {
                        "type": "actions",
                        "block_id": f"approval_{request_id}",
                        "elements": [
                            {
                                "type": "button",
                                "text": {"type": "plain_text", "text": "✅ Approve"},
                                "style": "primary",
                                "action_id": "approval_approve",
                                "value": f"appr:{request_id}:approve",
                            },
                            {
                                "type": "button",
                                "text": {"type": "plain_text", "text": "❌ Deny"},
                                "style": "danger",
                                "action_id": "approval_deny",
                                "value": f"appr:{request_id}:deny",
                            },
                        ],
                    },
                ],
            }

        return {
            "text": response.reply_text,
            "blocks": [
                {
                    "type": "context",
                    "elements": [{"type": "mrkdwn", "text": f"*{response.routing_explanation}*"}],
                },
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": response.reply_text},
                },
            ],
        }

    def parse_callback(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Parse Slack block_actions interaction payload into normalized approval decision."""
        actions = payload.get("actions")
        if not actions or not isinstance(actions, list) or len(actions) == 0:
            return {"error": "Missing or empty actions in payload"}

        action = actions[0]
        value = action.get("value", "")
        parts = value.split(":")
        if len(parts) != 3 or parts[0] != "appr":
            return {"error": f"Malformed action value: {value}"}

        request_id = parts[1]
        decision = parts[2]
        if decision not in ("approve", "deny"):
            return {"error": f"Unknown decision: {decision}"}

        if not request_id:
            return {"error": "Empty request_id in action value"}

        user_info = payload.get("user", {})
        return {
            "request_id": request_id,
            "decision": decision,
            "approved": decision == "approve",
            "user_id": str(user_info.get("id", "slack-user")),
            "surface": "slack",
        }
