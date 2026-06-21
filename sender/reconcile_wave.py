"""Reconcile accepted sends against webhook delivery statuses.

Joins wave_accepted.csv (what the API accepted) with message_statuses.csv
(delivery truth from the webhook), keyed by wamid. Each accepted message gets a
single latest status by priority — read > delivered > sent > failed — so the
totals reconcile: accepted == read + delivered + sent + failed + pending.
"""

import argparse
import csv
import os
from collections import Counter

DEFAULT_ACCEPTED = "exports/wave_accepted.csv"
DEFAULT_STATUSES = "exports/message_statuses.csv"
DEFAULT_REPORT = "exports/wave_report.csv"

_STATUS_PRIORITY = {"read": 4, "delivered": 3, "sent": 2, "failed": 1}
PENDING = "pending"

_REPORT_COLUMNS = [
    "customer_id", "name", "phone", "wamid", "latest_status", "error_code", "error_title",
]


def _read_csv(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_accepted(path: str) -> list[dict]:
    """Load accepted sends, keeping the first occurrence of each wamid."""
    seen: set[str] = set()
    rows: list[dict] = []
    for row in _read_csv(path):
        wamid = (row.get("wamid") or "").strip()
        if not wamid or wamid in seen:
            continue
        seen.add(wamid)
        rows.append(row)
    return rows


def load_statuses_by_wamid(path: str) -> dict[str, list[dict]]:
    """Group status callbacks by wamid (empty dict if the file is absent)."""
    grouped: dict[str, list[dict]] = {}
    if not os.path.exists(path):
        return grouped
    for row in _read_csv(path):
        wamid = (row.get("wamid") or "").strip()
        if wamid:
            grouped.setdefault(wamid, []).append(row)
    return grouped


def resolve_status(status_rows: list[dict]) -> tuple[str, str, str]:
    """Return (latest_status, error_code, error_title) for one wamid.

    Latest is by priority, not chronology: a message both delivered and later
    failed counts as delivered — the customer still received it.
    """
    if not status_rows:
        return PENDING, "", ""

    best = max(
        status_rows,
        key=lambda r: _STATUS_PRIORITY.get((r.get("status") or "").strip().lower(), 0),
    )
    latest = (best.get("status") or "").strip().lower() or PENDING

    error_code = error_title = ""
    for row in status_rows:
        if (row.get("error_code") or "").strip() or (row.get("error_title") or "").strip():
            error_code = (row.get("error_code") or "").strip()
            error_title = (row.get("error_title") or "").strip()
            if (row.get("status") or "").strip().lower() == "failed":
                break  # prefer the error attached to the failed event
    return latest, error_code, error_title


def reconcile(accepted: list[dict], statuses: dict[str, list[dict]]) -> list[dict]:
    report: list[dict] = []
    for row in accepted:
        wamid = (row.get("wamid") or "").strip()
        latest, error_code, error_title = resolve_status(statuses.get(wamid, []))
        report.append(
            {
                "customer_id": (row.get("customer_id") or "").strip(),
                "name": (row.get("name") or "").strip(),
                "phone": (row.get("phone") or "").strip(),
                "wamid": wamid,
                "latest_status": latest,
                "error_code": error_code,
                "error_title": error_title,
            }
        )
    return report


def write_report(report: list[dict], path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=_REPORT_COLUMNS)
        writer.writeheader()
        writer.writerows(report)


def print_summary(report: list[dict]) -> None:
    counts = Counter(r["latest_status"] for r in report)
    accepted = len(report)

    print("\n" + "=" * 52)
    print("Wave reconciliation report")
    print("=" * 52)
    print(f"  Accepted (200+wamid) : {accepted}")
    print(f"  read                 : {counts.get('read', 0)}")
    print(f"  delivered            : {counts.get('delivered', 0)}")
    print(f"  sent                 : {counts.get('sent', 0)}")
    print(f"  failed               : {counts.get('failed', 0)}")
    print(f"  pending (no webhook) : {counts.get(PENDING, 0)}")

    failures = [r for r in report if r["latest_status"] == "failed"]
    if failures:
        print("-" * 52)
        print("  Failed by error_code / error_title:")
        breakdown = Counter(
            (r["error_code"] or "?", r["error_title"] or "(no title)") for r in failures
        )
        for (code, title), n in breakdown.most_common():
            print(f"      [{code}] {title}: {n}")
    print("=" * 52)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--accepted", default=DEFAULT_ACCEPTED, help="wave_accepted.csv path")
    parser.add_argument("--statuses", default=DEFAULT_STATUSES, help="message_statuses.csv path")
    parser.add_argument("--out", default=DEFAULT_REPORT, help="output report CSV path")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if not os.path.exists(args.accepted):
        print(f"ERROR: accepted file not found: {args.accepted}")
        print("       (Run a wave first: python3 -m sender.wave_sender ...)")
        return 1

    accepted = load_accepted(args.accepted)
    statuses = load_statuses_by_wamid(args.statuses)
    if not os.path.exists(args.statuses):
        print(f"NOTE: {args.statuses} not found — all messages will show as 'pending'.")

    report = reconcile(accepted, statuses)
    write_report(report, args.out)
    print_summary(report)
    print(f"\nReport written: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
