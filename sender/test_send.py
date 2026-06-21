"""Send a single text message to TEST_PHONE — a manual integration check.

Makes a real API call unless --dry-run is passed.
"""

import argparse
import logging
import os

from dotenv import load_dotenv

from sender.whatsapp_sender import WhatsAppSender

DEFAULT_MESSAGE = "Zdravo! Ovo je test poruka. ✅"


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", default=DEFAULT_MESSAGE, help="Message body to send")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not call the API; log the payload instead",
    )
    args = parser.parse_args()

    configure_logging()
    load_dotenv()

    test_phone = os.getenv("TEST_PHONE", "").strip()
    if not test_phone:
        print("ERROR: TEST_PHONE is not set in your .env file.")
        return 1

    try:
        sender = WhatsAppSender.from_env(dry_run=args.dry_run)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    print(f"\nSending test message to {test_phone} "
          f"(dry_run={sender.config.dry_run}) ...\n")
    result = sender.send_text_message(test_phone, args.text)

    print("-" * 40)
    if result["ok"]:
        print("Result      : SUCCESS")
        print(f"Message id  : {result['message_id']}")
        print(f"Status code : {result['status_code']}")
    else:
        print("Result      : FAILED")
        print(f"Status code : {result['status_code']}")
        print(f"Error       : {result['error']}")
    print("-" * 40)

    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
