"""Send small, controlled waves with webhook-based delivery safety guards.

Meta caps business-initiated conversations at 250 per rolling 24h for a new
number (the cap rises as quality stays high), so instead of one big blast you
send small waves, watch the webhook for delivered/read, and advance --start-row
for the next wave once the window allows.

Safety properties:
* Default --limit is 20; there is no "send all" switch here.
* Stops immediately on the first API error.
* "Accepted" (HTTP 200 + wamid) is not "delivered" — delivery truth comes only
  from the webhook (api/webhook.py).
"""

import argparse
import csv
import logging
import os
import time
from datetime import datetime, timezone

from sender.reconcile_wave import load_accepted, load_statuses_by_wamid, resolve_status
from sender.template_sender import TEMPLATE_NAME, TemplateSender

logger = logging.getLogger("wave_sender")

DEFAULT_INPUT = "exports/final_customers.csv"
ATTEMPTS_CSV = "exports/wave_attempts.csv"
ACCEPTED_CSV = "exports/wave_accepted.csv"
STATUSES_CSV = "exports/message_statuses.csv"

DEFAULT_LIMIT = 20
DEFAULT_DELAY = 1.0

DEFAULT_MAX_FAIL_RATE = 0.25
DEFAULT_MAX_131049 = 3
# Cloud API code for quality/engagement throttling ("not delivered to maintain
# healthy ecosystem engagement") — the early-warning sign to back off.
ERROR_131049 = "131049"

_ATTEMPT_COLUMNS = [
    "customer_id", "name", "phone", "wamid", "status_code", "accepted", "error", "sent_at",
]
_ACCEPTED_COLUMNS = ["customer_id", "name", "phone", "wamid", "sent_at"]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_customers(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        rows = []
        for row in csv.DictReader(fh):
            phone = (row.get("phone") or "").strip()
            if not phone:
                continue
            rows.append({
                "customer_id": (row.get("customer_id") or "").strip(),
                "name": (row.get("name") or "").strip(),
                "phone": phone,
            })
    return rows


def _append_csv(path: str, columns: list[str], row: dict) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    is_new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        if is_new:
            writer.writeheader()
        writer.writerow({k: row.get(k, "") for k in columns})


def evaluate_safety(accepted_path: str, statuses_path: str) -> dict | None:
    """Join accepted wamids with webhook statuses to measure delivery health.

    Messages with no webhook status yet (pending) are excluded from the ratio so
    early sends aren't judged on zero data. Returns None if nothing is accepted.
    """
    if not os.path.exists(accepted_path):
        return None
    accepted = load_accepted(accepted_path)
    statuses = load_statuses_by_wamid(statuses_path)

    evaluated = failed = count_131049 = 0
    for row in accepted:
        wamid = (row.get("wamid") or "").strip()
        status_rows = statuses.get(wamid, [])
        if not status_rows:
            continue
        evaluated += 1
        latest, error_code, _ = resolve_status(status_rows)
        if latest == "failed":
            failed += 1
            if error_code.strip() == ERROR_131049:
                count_131049 += 1

    return {
        "accepted": len(accepted),
        "evaluated": evaluated,
        "failed": failed,
        "count_131049": count_131049,
        "fail_rate": (failed / evaluated) if evaluated else 0.0,
    }


def safety_stop_reason(stats: dict, max_fail_rate: float, max_131049: int) -> str | None:
    if stats["count_131049"] > max_131049:
        return (
            f"131049 (quality throttling) count = {stats['count_131049']} "
            f"exceeds max {max_131049}"
        )
    if stats["fail_rate"] > max_fail_rate:
        return (
            f"failure rate {stats['fail_rate']:.0%} exceeds max {max_fail_rate:.0%} "
            f"({stats['failed']}/{stats['evaluated']} evaluated)"
        )
    return None


class WaveSender:
    """Sends one controlled wave, logging every attempt and stopping on error."""

    def __init__(
        self,
        sender: TemplateSender,
        attempts_csv: str = ATTEMPTS_CSV,
        accepted_csv: str = ACCEPTED_CSV,
        statuses_csv: str = STATUSES_CSV,
        delay: float = DEFAULT_DELAY,
        max_fail_rate: float = DEFAULT_MAX_FAIL_RATE,
        max_131049: int = DEFAULT_MAX_131049,
    ):
        self.sender = sender
        self.attempts_csv = attempts_csv
        self.accepted_csv = accepted_csv
        self.statuses_csv = statuses_csv
        self.delay = delay
        self.max_fail_rate = max_fail_rate
        self.max_131049 = max_131049
        self.accepted: list[dict] = []
        self.stopped_on_error: dict | None = None
        self.stopped_safety: str | None = None
        self.last_safety_stats: dict | None = None
        self._warned_no_data = False

    @property
    def dry_run(self) -> bool:
        return self.sender.config.dry_run

    def send_wave(self, customers: list[dict]) -> None:
        total = len(customers)
        for index, customer in enumerate(customers, start=1):
            logger.info(
                "[%d/%d] customer_id=%s %s",
                index, total, customer["customer_id"], customer["phone"],
            )
            result = self.sender.send_template_message(customer["phone"], customer["name"])
            sent_at = _utc_now()

            attempt = {
                "customer_id": customer["customer_id"],
                "name": customer["name"],
                "phone": customer["phone"],
                "wamid": result.get("message_id") or "",
                "status_code": result.get("status_code") or "",
                "accepted": result["ok"],
                "error": result.get("error") or "",
                "sent_at": sent_at,
            }
            if not self.dry_run:
                _append_csv(self.attempts_csv, _ATTEMPT_COLUMNS, attempt)

            if result["ok"]:
                accepted_row = {
                    "customer_id": customer["customer_id"],
                    "name": customer["name"],
                    "phone": customer["phone"],
                    "wamid": result["message_id"],
                    "sent_at": sent_at,
                }
                self.accepted.append(accepted_row)
                if not self.dry_run:
                    _append_csv(self.accepted_csv, _ACCEPTED_COLUMNS, accepted_row)
            else:
                self.stopped_on_error = attempt
                logger.error(
                    "API error on customer_id=%s (%s): %s — STOPPING WAVE.",
                    customer["customer_id"], result.get("status_code"), result.get("error"),
                )
                break

            # After each successful send, re-check delivery health and stop early
            # if a guard threshold is exceeded.
            reason = self._check_safety()
            if reason:
                self.stopped_safety = reason
                logger.error("SAFETY STOP after %d sends: %s", index, reason)
                break

            if not self.dry_run and index < total:
                time.sleep(self.delay)

    def _check_safety(self) -> str | None:
        if self.dry_run:
            return None

        stats = evaluate_safety(self.accepted_csv, self.statuses_csv)
        self.last_safety_stats = stats
        if not stats or stats["evaluated"] == 0:
            if not self._warned_no_data:
                logger.warning(
                    "Safety guard: no webhook status data yet — cannot evaluate "
                    "delivery health; continuing. Make sure api/webhook.py is "
                    "running and subscribed so failures can halt the wave."
                )
                self._warned_no_data = True
            return None
        return safety_stop_reason(stats, self.max_fail_rate, self.max_131049)


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--input", default=DEFAULT_INPUT, help="Customer CSV to read")
    parser.add_argument(
        "--start-row", type=int, default=1, help="1-based row in the CSV to start from"
    )
    parser.add_argument(
        "--limit", type=int, default=DEFAULT_LIMIT,
        help=f"Max sends in this wave (default {DEFAULT_LIMIT})",
    )
    parser.add_argument(
        "--delay", type=float, default=DEFAULT_DELAY,
        help="Seconds between sends (rate limiting)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Do not call the API and write no files; preview only",
    )
    parser.add_argument(
        "--max-fail-rate", type=float, default=DEFAULT_MAX_FAIL_RATE,
        help=f"Stop the wave if the failure rate exceeds this (default {DEFAULT_MAX_FAIL_RATE})",
    )
    parser.add_argument(
        "--max-131049", type=int, default=DEFAULT_MAX_131049,
        help=f"Stop if 131049 (quality throttling) failures exceed this (default {DEFAULT_MAX_131049})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging()

    if not os.path.exists(args.input):
        print(f"ERROR: input file not found: {args.input}")
        return 1
    if args.limit <= 0:
        print("ERROR: --limit must be a positive number.")
        return 1

    try:
        sender = TemplateSender.from_env(dry_run=args.dry_run)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    customers = load_customers(args.input)
    start = max(args.start_row, 1)
    wave = customers[start - 1: start - 1 + args.limit]

    print("\n" + "=" * 52)
    print(f"Wave — template '{TEMPLATE_NAME}' (dry_run={args.dry_run})")
    print("=" * 52)
    print(f"  Customers in file : {len(customers)}")
    print(f"  Start row         : {start}")
    print(f"  Wave size (limit) : {args.limit}")
    print(f"  This wave         : rows {start}..{start + len(wave) - 1} ({len(wave)} sends)")
    print(f"  Safety guard      : max fail-rate {args.max_fail_rate:.0%}, "
          f"max 131049 {args.max_131049}")
    print("=" * 52 + "\n")

    if not wave:
        print("Nothing to send — start row is past the end of the file.")
        return 0

    waver = WaveSender(
        sender,
        delay=args.delay,
        max_fail_rate=args.max_fail_rate,
        max_131049=args.max_131049,
    )
    waver.send_wave(wave)
    _print_summary(waver, args, wave)

    return 2 if (waver.stopped_on_error or waver.stopped_safety) else 0


def _print_summary(waver: WaveSender, args: argparse.Namespace, wave: list[dict]) -> None:
    if waver.stopped_on_error:
        banner = "  (STOPPED ON API ERROR)"
    elif waver.stopped_safety:
        banner = "  (STOPPED BY SAFETY GUARD)"
    else:
        banner = ""
    print("\n" + "=" * 52)
    print("Wave summary" + banner)
    print("=" * 52)
    print(f"  Attempted : {len(waver.accepted) + (1 if waver.stopped_on_error else 0)}")
    print(f"  Accepted  : {len(waver.accepted)}  (HTTP 200 + wamid)")
    if waver.stopped_on_error:
        e = waver.stopped_on_error
        print(f"  Stopped at: customer_id={e['customer_id']} {e['phone']}")
        print(f"  Reason    : ({e['status_code']}) {e['error']}")
    if waver.stopped_safety:
        print(f"  SAFETY STOP reason: {waver.stopped_safety}")
    if waver.last_safety_stats:
        s = waver.last_safety_stats
        print(f"  Delivery health   : {s['failed']}/{s['evaluated']} failed "
              f"({s['fail_rate']:.0%}), 131049={s['count_131049']} "
              f"[{s['accepted'] - s['evaluated']} pending]")
    if waver.dry_run:
        print("\n  DRY-RUN: no messages sent, no files written.")
    else:
        print(f"\n  Attempts log : {ATTEMPTS_CSV}")
        print(f"  Accepted log : {ACCEPTED_CSV}")
    print("  NOTE: 'accepted' != 'delivered'. Delivery truth comes from the")
    print("        webhook (api/webhook.py): sent -> delivered -> read / failed.")
    print("=" * 52)


if __name__ == "__main__":
    raise SystemExit(main())
