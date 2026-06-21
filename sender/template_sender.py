"""Sends an approved WhatsApp message template to explicit phone numbers.

This is the careful step before bulk sending: numbers are passed on the command
line, nothing is read from a CSV, and sends are rate-limited. The template name
and language default to the WHATSAPP_TEMPLATE / WHATSAPP_TEMPLATE_LANG
environment variables, mapping {{1}} to the customer name.
"""

import argparse
import logging
import os
import time

from sender.whatsapp_sender import WhatsAppSender, normalize_recipient

logger = logging.getLogger(__name__)

TEMPLATE_NAME = os.getenv("WHATSAPP_TEMPLATE", "trex_invite")
TEMPLATE_LANG = os.getenv("WHATSAPP_TEMPLATE_LANG", "en")

DEFAULT_CUSTOMER_NAME = "Kupac"
DEFAULT_DELAY = 1.0


def build_template_payload(recipient: str, customer_name: str) -> dict:
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": recipient,
        "type": "template",
        "template": {
            "name": TEMPLATE_NAME,
            "language": {"code": TEMPLATE_LANG},
            "components": [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": customer_name}],
                }
            ],
        },
    }


class TemplateSender(WhatsAppSender):
    def send_template_message(self, phone: str, customer_name: str) -> dict:
        recipient = normalize_recipient(phone)
        if not recipient:
            return self._result(ok=False, error=f"Invalid recipient phone: {phone!r}")

        name = (customer_name or DEFAULT_CUSTOMER_NAME).strip()
        payload = build_template_payload(recipient, name)
        logger.info("Sending template '%s' to %s (name=%s)", TEMPLATE_NAME, recipient, name)
        return self._post_message(payload, recipient)

    def send_to_phones(
        self,
        phones: list[str],
        customer_name: str = DEFAULT_CUSTOMER_NAME,
        delay: float = DEFAULT_DELAY,
    ) -> list[dict]:
        results: list[dict] = []
        total = len(phones)
        for index, phone in enumerate(phones, start=1):
            logger.info("[%d/%d] -> %s", index, total, phone)
            result = self.send_template_message(phone, customer_name)
            results.append({"phone": phone, **result})

            if not self.config.dry_run and index < total:
                time.sleep(delay)
        return results


def _parse_phones(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(",") if p.strip()]


def _print_summary(results: list[dict]) -> None:
    print("\n" + "=" * 48)
    print("Template send summary")
    print("=" * 48)
    sent = failed = 0
    for r in results:
        if r["ok"]:
            sent += 1
            print(f"  OK    {r['phone']:<18} id={r['message_id']}")
        else:
            failed += 1
            print(f"  FAIL  {r['phone']:<18} ({r['status_code']}) {r['error']}")
    print("-" * 48)
    print(f"  Sent: {sent}   Failed: {failed}   Total: {len(results)}")
    print("=" * 48)


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--phones",
        required=True,
        help='Comma-separated recipient numbers, e.g. "+381641234567,+381651234568"',
    )
    parser.add_argument(
        "--name",
        default=DEFAULT_CUSTOMER_NAME,
        help="Value for the {{1}} body parameter (applied to all numbers)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help="Seconds to wait between sends (rate limiting)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not call the API; log the payloads instead",
    )
    args = parser.parse_args()

    configure_logging()

    phones = _parse_phones(args.phones)
    if not phones:
        print("ERROR: no valid phone numbers provided via --phones.")
        return 1

    try:
        sender = TemplateSender.from_env(dry_run=args.dry_run)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    print(f"\nSending template '{TEMPLATE_NAME}' (lang={TEMPLATE_LANG}) to "
          f"{len(phones)} number(s) (dry_run={sender.config.dry_run}) ...\n")
    results = sender.send_to_phones(phones, customer_name=args.name, delay=args.delay)
    _print_summary(results)

    return 0 if all(r["ok"] for r in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
