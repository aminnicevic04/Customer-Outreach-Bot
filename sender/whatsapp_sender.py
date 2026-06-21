"""WhatsApp Cloud API client for single text messages.

Configuration is read from environment variables (via a local .env file):

    WHATSAPP_TOKEN     access token for the WhatsApp Business app
    PHONE_NUMBER_ID    the Cloud API phone number id (the sender)
    WHATSAPP_DRY_RUN   optional: "1"/"true" to log instead of actually sending
"""

import logging
import os
import re
from dataclasses import dataclass

import requests
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

GRAPH_API_VERSION = "v25.0"
GRAPH_API_BASE = "https://graph.facebook.com"
DEFAULT_TIMEOUT = 15


@dataclass
class WhatsAppConfig:
    token: str
    phone_number_id: str
    dry_run: bool = False

    @classmethod
    def from_env(cls, dry_run: bool | None = None) -> "WhatsAppConfig":
        """Build config from the environment; raise RuntimeError if required vars are missing."""
        load_dotenv()
        token = os.getenv("WHATSAPP_TOKEN", "").strip()
        phone_number_id = os.getenv("PHONE_NUMBER_ID", "").strip()

        missing = [
            name
            for name, value in (
                ("WHATSAPP_TOKEN", token),
                ("PHONE_NUMBER_ID", phone_number_id),
            )
            if not value
        ]
        if missing:
            raise RuntimeError(
                f"Missing required environment variable(s): {', '.join(missing)}. "
                "Set them in your .env file."
            )

        if dry_run is None:
            dry_run = os.getenv("WHATSAPP_DRY_RUN", "").strip().lower() in {
                "1", "true", "yes", "on",
            }
        return cls(token=token, phone_number_id=phone_number_id, dry_run=dry_run)


def normalize_recipient(phone: str) -> str:
    """Return the recipient in Cloud-API form: digits only, no leading '+'."""
    return re.sub(r"\D", "", phone or "")


class WhatsAppSender:
    """Sends single text messages through the WhatsApp Cloud API."""

    def __init__(self, config: WhatsAppConfig, timeout: int = DEFAULT_TIMEOUT):
        self.config = config
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {config.token}",
                "Content-Type": "application/json",
            }
        )

    @classmethod
    def from_env(
        cls, dry_run: bool | None = None, timeout: int = DEFAULT_TIMEOUT
    ) -> "WhatsAppSender":
        return cls(WhatsAppConfig.from_env(dry_run=dry_run), timeout=timeout)

    @property
    def endpoint(self) -> str:
        return (
            f"{GRAPH_API_BASE}/{GRAPH_API_VERSION}/"
            f"{self.config.phone_number_id}/messages"
        )

    def send_text_message(self, phone: str, text: str) -> dict:
        recipient = normalize_recipient(phone)
        if not recipient:
            return self._result(ok=False, error=f"Invalid recipient phone: {phone!r}")
        if not text or not text.strip():
            return self._result(ok=False, error="Message text must not be empty")

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "text",
            "text": {"preview_url": False, "body": text},
        }
        return self._post_message(payload, recipient)

    def _post_message(self, payload: dict, recipient: str) -> dict:
        """POST a built message *payload*, applying dry-run, timeout and error handling."""
        if self.config.dry_run:
            logger.info("[DRY-RUN] Would POST to %s payload=%s", self.endpoint, payload)
            return self._result(
                ok=True, status_code=None, message_id="dry-run", raw={"dry_run": True}
            )

        logger.info("Sending WhatsApp message to %s", recipient)
        try:
            response = self._session.post(
                self.endpoint, json=payload, timeout=self.timeout
            )
        except requests.exceptions.Timeout:
            logger.error("Request timed out after %ss", self.timeout)
            return self._result(ok=False, error=f"Timeout after {self.timeout}s")
        except requests.exceptions.RequestException as exc:
            logger.error("Network error: %s", exc)
            return self._result(ok=False, error=f"Network error: {exc}")

        return self._handle_response(response)

    def _handle_response(self, response: requests.Response) -> dict:
        try:
            body = response.json()
        except ValueError:
            body = {"raw_text": response.text}

        if response.ok:
            message_id = (
                body.get("messages", [{}])[0].get("id")
                if isinstance(body.get("messages"), list)
                else None
            )
            logger.info("Message accepted (id=%s)", message_id)
            return self._result(
                ok=True,
                status_code=response.status_code,
                message_id=message_id,
                raw=body,
            )

        error = body.get("error", {}) if isinstance(body, dict) else {}
        message = error.get("message", "Unknown error")
        logger.error(
            "API error %s: %s (code=%s)",
            response.status_code, message, error.get("code"),
        )
        return self._result(
            ok=False, status_code=response.status_code, error=message, raw=body
        )

    @staticmethod
    def _result(
        ok: bool,
        status_code: int | None = None,
        message_id: str | None = None,
        error: str | None = None,
        raw: dict | None = None,
    ) -> dict:
        return {
            "ok": ok,
            "status_code": status_code,
            "message_id": message_id,
            "error": error,
            "raw": raw,
        }
