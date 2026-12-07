"""Outbound message delivery channels with retry support."""

from __future__ import annotations

import time
import uuid
from abc import ABC, abstractmethod

import httpx

from src.schemas.audit import DeliveryResult


class Notifier(ABC):
    """Abstract delivery transport for email / DM / webhook notifications."""

    @abstractmethod
    def send(self, channel: str, recipient: str | None, message: str) -> DeliveryResult:
        """Deliver an outbound message."""


class SimulatedNotifier(Notifier):
    """In-memory / logged simulated delivery channel for local runs and demos."""

    def __init__(self, *, fail_times: int = 0) -> None:
        self.fail_times = fail_times
        self.sent_messages: list[dict[str, str | None]] = []
        self._attempts_seen = 0

    def send(self, channel: str, recipient: str | None, message: str) -> DeliveryResult:
        self._attempts_seen += 1
        if self._attempts_seen <= self.fail_times:
            raise ConnectionError("Simulated transient delivery failure")
        msg_id = f"sim_{uuid.uuid4().hex[:10]}"
        self.sent_messages.append(
            {
                "id": msg_id,
                "channel": channel,
                "recipient": recipient,
                "message": message,
            }
        )
        return DeliveryResult(
            success=True,
            channel=channel,
            attempts=1,
            provider_message_id=msg_id,
        )


class WebhookNotifier(Notifier):
    """Optional real HTTP webhook notifier (e.g., Zapier / n8n / Slack / WhatsApp relay)."""

    def __init__(self, webhook_url: str, *, timeout_seconds: float = 10.0) -> None:
        if not webhook_url:
            raise ValueError("OUTBOUND_WEBHOOK_URL must be configured for WebhookNotifier.")
        self.webhook_url = webhook_url
        self.timeout_seconds = timeout_seconds

    def send(self, channel: str, recipient: str | None, message: str) -> DeliveryResult:
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.post(
                self.webhook_url,
                json={"channel": channel, "recipient": recipient, "message": message},
            )
            resp.raise_for_status()
        return DeliveryResult(
            success=True,
            channel=channel,
            attempts=1,
            provider_message_id=f"wh_{uuid.uuid4().hex[:10]}",
        )


def deliver_with_retries(
    notifier: Notifier,
    *,
    channel: str,
    recipient: str | None,
    message: str,
    max_retries: int = 2,
) -> DeliveryResult:
    """Attempt outbound delivery with exponential backoff on failure."""
    last_err: Exception | None = None
    attempts = 0
    for attempt in range(max_retries + 1):
        attempts = attempt + 1
        try:
            res = notifier.send(channel, recipient, message)
            res.attempts = attempts
            return res
        except Exception as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(0.05 * (2**attempt))

    return DeliveryResult(
        success=False,
        channel=channel,
        attempts=attempts,
        error=str(last_err),
    )
