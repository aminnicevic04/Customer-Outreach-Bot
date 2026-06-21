#!/usr/bin/env python3
"""Extraction pipeline entry point.

Reads a WhatsApp chat export, extracts unique customers (name + normalised
phone), stores them in SQLite and writes two CSV exports: a full audit list
(customers.csv) and a clean, campaign-ready list (final_customers.csv).
"""

import argparse
import logging

from database import CustomerDB, export_csv, export_final_csv
from parser import iter_messages, parse_customer
from utils import read_text

logger = logging.getLogger("customer_bot")


def configure_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def run(
    input_path: str,
    db_path: str,
    csv_path: str,
    final_csv_path: str,
    source: str,
) -> None:
    logger.info("Reading export: %s", input_path)
    raw = read_text(input_path)

    total_messages = parsed = inserted = duplicates = 0

    with CustomerDB(db_path) as db:
        logger.info("Parsing messages and extracting customers (source=%s)", source)
        for message in iter_messages(raw.splitlines()):
            total_messages += 1
            customer = parse_customer(message, source=source)
            if customer is None:
                continue
            parsed += 1
            if db.add(customer):
                inserted += 1
            else:
                duplicates += 1
        db.conn.commit()
        logger.info(
            "Extraction done: %d messages, %d customers, %d new, %d duplicates",
            total_messages, parsed, inserted, duplicates,
        )

        rows_full = export_csv(db, csv_path)
        rows_final = export_final_csv(db, final_csv_path)
        stats = db.stats()

    _print_report(
        total_messages, parsed, inserted, duplicates,
        stats, rows_full, rows_final,
        db_path, csv_path, final_csv_path,
    )


def _print_report(
    total_messages, parsed, inserted, duplicates,
    stats, rows_full, rows_final,
    db_path, csv_path, final_csv_path,
) -> None:
    print("\nCustomer extraction complete")
    print("=" * 40)
    print("Pipeline")
    print(f"  Messages scanned    : {total_messages}")
    print(f"  Customers parsed    : {parsed}")
    print(f"  Duplicates skipped  : {duplicates}")
    print(f"  New customers       : {inserted}")
    print("Database")
    print(f"  Unique total        : {stats['total']}")
    print(f"  Campaign-ready (ok) : {stats['valid']}")
    print(f"  Flagged invalid     : {stats['invalid']}")
    print("  By source           :")
    for src, n in sorted(stats["by_source"].items()):
        print(f"      {src:<16}: {n}")
    print("Exports")
    print(f"  Full CSV rows       : {rows_full}  -> {csv_path}")
    print(f"  Final CSV rows      : {rows_final}  -> {final_csv_path}")
    print(f"  Database            : {db_path}")
    print("=" * 40)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", default="exports/chat.txt", help="Path to the WhatsApp export file"
    )
    parser.add_argument(
        "--db", default="database/customers.db", help="Path to the SQLite database"
    )
    parser.add_argument(
        "--csv", default="exports/customers.csv", help="Full CSV export path"
    )
    parser.add_argument(
        "--final-csv",
        default="exports/final_customers.csv",
        help="Clean, campaign-ready CSV export path",
    )
    parser.add_argument(
        "--source", default="whatsapp", help="Acquisition channel tag for this batch"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable debug logging"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging(args.verbose)
    try:
        run(args.input, args.db, args.csv, args.final_csv, args.source)
    except FileNotFoundError:
        logger.error("Input file not found: %s", args.input)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
