"""Transactional email behind a small provider interface.

Provider is chosen per send from the environment, so a Render config change takes
effect without code changes:

  EMAIL_PROVIDER   "resend" to send through Resend (https://resend.com). Anything
                   else, or unset, disables sending (messages are dropped and a
                   warning without any message content is logged).
  RESEND_API_KEY   Resend API key (secret; set only in the Render Dashboard).
  EMAIL_FROM       Sender, e.g. "Vocabist <no-reply@yourdomain.com>". The domain
                   must be verified in Resend.

Logging rule: never log message bodies, subjects with personal data, recipients,
or provider responses. Reset emails contain single-use tokens.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Optional

import httpx

log = logging.getLogger("vocabist.email")

RESEND_ENDPOINT = "https://api.resend.com/emails"


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    text: str
    html: str


class EmailNotConfigured(RuntimeError):
    """No provider is configured; nothing was sent."""


class EmailSendFailed(RuntimeError):
    """The provider rejected or did not accept the message."""


class EmailSender:
    name = "base"

    async def send(self, message: EmailMessage) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class DisabledSender(EmailSender):
    name = "disabled"

    async def send(self, message: EmailMessage) -> None:
        log.warning('{"event": "email_not_configured"}')
        raise EmailNotConfigured("EMAIL_PROVIDER is not set to a supported provider")


class ResendSender(EmailSender):
    name = "resend"

    def __init__(self, api_key: str, sender: str, timeout_s: float = 10.0):
        self._api_key = api_key
        self._sender = sender
        self._timeout_s = timeout_s

    async def send(self, message: EmailMessage) -> None:
        payload = {
            "from": self._sender,
            "to": [message.to],
            "subject": message.subject,
            "text": message.text,
            "html": message.html,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout_s) as client:
                r = await client.post(
                    RESEND_ENDPOINT,
                    json=payload,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                )
        except httpx.HTTPError as e:
            # Type only: the exception text can include the request.
            raise EmailSendFailed(f"transport error: {type(e).__name__}") from None
        if r.status_code >= 300:
            raise EmailSendFailed(f"provider status {r.status_code}")


_override: Optional[EmailSender] = None


def set_email_sender(sender: Optional[EmailSender]) -> None:
    """Tests: force a sender (None restores environment-based selection)."""
    global _override
    _override = sender


def get_email_sender() -> EmailSender:
    if _override is not None:
        return _override
    provider = (os.environ.get("EMAIL_PROVIDER") or "").strip().lower()
    if provider == "resend":
        key = (os.environ.get("RESEND_API_KEY") or "").strip()
        sender = (os.environ.get("EMAIL_FROM") or "").strip()
        if key and sender:
            return ResendSender(key, sender)
        log.warning('{"event": "email_misconfigured", "provider": "resend", "has_key": %s, "has_from": %s}',
                    str(bool(key)).lower(), str(bool(sender)).lower())
    return DisabledSender()


def email_configured() -> bool:
    return not isinstance(get_email_sender(), DisabledSender)
