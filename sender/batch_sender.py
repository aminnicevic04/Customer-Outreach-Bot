"""CSV batch sender for the approved template, safe by default.

Reads a customer CSV and sends the template to each customer, mapping the name
to the {{1}} body parameter. Sends at most --limit customers unless --all is
passed, keeps a persistent sent log so a number is never messaged twice (even
across runs), supports --dry-run, and survives Ctrl-C without losing progress.

For new numbers prefer sender.wave_sender, which adds webhook-based delivery
safety guards.
"""

import argparse
import csv
import logging
import os
import time
from datetime import datetime, timezone

from sender.template_sender import TEMPLATE_NAME, TemplateSender
from sender.whatsapp_sender import normalize_recipient

logger = logging.getLogger(__name__)

DEFAULT_INPUT = "exports/final_customers.csv"
DEFAULT_SENT_LOG = "exports/sent_log.csv"
DEFAULT_SUCCESS_CSV = "exports/successful_sends.csv"
DEFAULT_FAILED_CSV = "exports/failed_sends.csv"

DEFAULT_LIMIT = 5
DEFAULT_DELAY = 1.0

_SENT_LOG_COLUMNS = ["customer_id", "name", "phone", "message_id", "sent_at"]
_SUCCESS_COLUMNS = ["customer_id", "name", "phone", "message_id", "status_code", "sent_at"]
_FAILED_COLUMNS = ["customer_id", "name", "phone", "status_code", "error"]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_customers(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        rows = []
        for row in csv.DictReader(fh):
            phone = (row.get("phone") or "").strip()
            if not phone:
                continue
            rows.append(
                {
                    "customer_id": (row.get("customer_id") or "").strip(),
                    "name": (row.get("name") or "").strip(),
                    "phone": phone,
                }
            )
    return rows


def load_sent_phones(path: str) -> set[str]:
    if not os.path.exists(path):
        return set()
    sent: set[str] = set()
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            normalized = normalize_recipient(row.get("phone", ""))
            if normalized:
                sent.add(normalized)
    return sent


def _append_row(path: str, columns: list[str], row: dict) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    is_new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        if is_new:
            writer.writeheader()
        writer.writerow({k: row.get(k, "") for k in columns})


def _write_report(path: str, columns: list[str], rows: list[dict]) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in columns})


class BatchSender:
    """A safe, resumable CSV batch send of the approved template."""

    def __init__(
        self,
        sender: TemplateSender,
        sent_log_path: str = DEFAULT_SENT_LOG,
        delay: float = DEFAULT_DELAY,
    ):
        self.sender = sender
        self.sent_log_path = sent_log_path
        self.delay = delay
        self.successes: list[dict] = []
        self.failures: list[dict] = []
        self.interrupted = False

    @property
    def dry_run(self) -> bool:
        return self.sender.config.dry_run

    def select(self, customers: list[dict], start_from: int, limit: int | None) -> list[dict]:
        """Apply the 1-based start offset, skip already-sent numbers, then cap to *limit*."""
        if start_from > 1:
            customers = customers[start_from - 1:]

        already_sent = load_sent_phones(self.sent_log_path)
        eligible = [
            c for c in customers
            if normalize_recipient(c["phone"]) not in already_sent
        ]
        self._skipped_already_sent = len(customers) - len(eligible)

        if limit is not None:
            eligible = eligible[:limit]
        return eligible

    def run(self, customers: list[dict]) -> None:
        total = len(customers)
        try:
            for index, customer in enumerate(customers, start=1):
                logger.info(
                    "[%d/%d] customer_id=%s %s",
                    index, total, customer["customer_id"], customer["phone"],
                )
                result = self.sender.send_template_message(
                    customer["phone"], customer["name"]
                )
                self._record(customer, result)

                if not self.dry_run and index < total:
                    time.sleep(self.delay)
        except KeyboardInterrupt:
            self.interrupted = True
            logger.warning("Interrupted by user — stopping after current item.")

    def _record(self, customer: dict, result: dict) -> None:
        if result["ok"]:
            row = {
                "customer_id": customer["customer_id"],
                "name": customer["name"],
                "phone": customer["phone"],
                "message_id": result["message_id"],
                "status_code": result["status_code"],
                "sent_at": _utc_now(),
            }
            self.successes.append(row)
            # Persist immediately so an interruption can't cause a re-send.
            if not self.dry_run:
                _append_row(self.sent_log_path, _SENT_LOG_COLUMNS, row)
        else:
            self.failures.append(
                {
                    "customer_id": customer["customer_id"],
                    "name": customer["name"],
                    "phone": customer["phone"],
                    "status_code": result["status_code"],
                    "error": result["error"],
                }
            )

    def write_reports(self, success_path: str, failed_path: str) -> None:
        if self.dry_run:
            return
        _write_report(success_path, _SUCCESS_COLUMNS, self.successes)
        _write_report(failed_path, _FAILED_COLUMNS, self.failures)


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                      formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default=DEFAULT_INPUT, help="Customer CSV to read")
    parser.add_argument(
        "--limit", type=int, default=DEFAULT_LIMIT,
        help=f"Max customers to send this run (default {DEFAULT_LIMIT})",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="Send to ALL eligible customers (overrides --limit). Use with care.",
    )
    parser.add_argument(
        "--start-from", type=int, default=1,
        help="1-based row position in the CSV to start from",
    )
    parser.add_argument(
        "--delay", type=float, default=DEFAULT_DELAY,
        help="Seconds to wait between sends (rate limiting)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Do not call the API and do not write any files; preview only",
    )
    parser.add_argument("--sent-log", default=DEFAULT_SENT_LOG, help="Sent-log CSV path")
    parser.add_argument("--success-csv", default=DEFAULT_SUCCESS_CSV)
    parser.add_argument("--failed-csv", default=DEFAULT_FAILED_CSV)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging()

    if not os.path.exists(args.input):
        print(f"ERROR: input file not found: {args.input}")
        return 1

    try:
        sender = TemplateSender.from_env(dry_run=args.dry_run)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    customers = load_customers(args.input)
    batch = BatchSender(sender, sent_log_path=args.sent_log, delay=args.delay)

    limit = None if args.all else args.limit
    selected = batch.select(customers, start_from=args.start_from, limit=limit)

    print("\n" + "=" * 52)
    print(f"Batch send — template '{TEMPLATE_NAME}' (dry_run={batch.dry_run})")
    print("=" * 52)
    print(f"  Customers in file     : {len(customers)}")
    print(f"  Skipped (already sent): {batch._skipped_already_sent}")
    print(f"  Selected to send      : {len(selected)}"
          f"{'  [ALL]' if args.all else f'  (limit {args.limit})'}")
    print("=" * 52 + "\n")

    if not selected:
        print("Nothing to send. (All selected customers are already sent, "
              "or the range is empty.)")
        return 0

    batch.run(selected)
    batch.write_reports(args.success_csv, args.failed_csv)
    _print_summary(batch, args)

    if batch.interrupted:
        return 130
    return 0 if not batch.failures else 2


def _print_summary(batch: BatchSender, args: argparse.Namespace) -> None:
    print("\n" + "=" * 52)
    print("Batch send summary" + ("  (INTERRUPTED)" if batch.interrupted else ""))
    print("=" * 52)
    print(f"  Succeeded : {len(batch.successes)}")
    print(f"  Failed    : {len(batch.failures)}")
    if batch.failures:
        print("  Failures:")
        for f in batch.failures:
            print(f"    FAIL {f['phone']:<16} ({f['status_code']}) {f['error']}")
    if batch.dry_run:
        print("\n  DRY-RUN: no messages sent, no files written.")
    else:
        print(f"\n  Sent log    : {args.sent_log}")
        print(f"  Success CSV : {args.success_csv}")
        print(f"  Failed CSV  : {args.failed_csv}")
    print("=" * 52)


if __name__ == "__main__":
    raise SystemExit(main())
