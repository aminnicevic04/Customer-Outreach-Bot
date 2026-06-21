"""SQLite storage and CSV export for extracted customers.

De-duplication is enforced by the UNIQUE constraint on the phone column, so
callers never have to check for duplicates themselves.
"""

import csv
import logging
import os
import sqlite3

from parser import Customer

logger = logging.getLogger(__name__)

_SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")

_FULL_COLUMNS = ["customer_id", "name", "phone", "source", "is_valid", "created_at"]
# The campaign export omits is_valid — every row in it is valid by definition.
_FINAL_COLUMNS = ["customer_id", "name", "phone", "source", "created_at"]


class CustomerDB:
    """SQLite database of unique customers; usable as a context manager."""

    def __init__(self, path: str):
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)

        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()
        logger.debug("Opened customer database at %s", path)

    def _init_schema(self) -> None:
        with open(_SCHEMA_PATH, "r", encoding="utf-8") as fh:
            self.conn.executescript(fh.read())
        self.conn.commit()

    def add(self, customer: Customer) -> bool:
        """Insert *customer*; return True if newly added, False if a duplicate."""
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO customers (name, phone, source, is_valid) "
            "VALUES (?, ?, ?, ?)",
            (customer.name, customer.phone, customer.source, int(customer.is_valid)),
        )
        return cur.rowcount > 0

    def all(self, only_valid: bool = False) -> list[sqlite3.Row]:
        sql = (
            "SELECT customer_id, name, phone, source, is_valid, created_at "
            "FROM customers"
        )
        if only_valid:
            sql += " WHERE is_valid = 1"
        sql += " ORDER BY customer_id"
        return self.conn.execute(sql).fetchall()

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]

    def stats(self) -> dict:
        total = self.count()
        valid = self.conn.execute(
            "SELECT COUNT(*) FROM customers WHERE is_valid = 1"
        ).fetchone()[0]
        by_source = {
            row["source"]: row["n"]
            for row in self.conn.execute(
                "SELECT source, COUNT(*) AS n FROM customers GROUP BY source"
            )
        }
        return {
            "total": total,
            "valid": valid,
            "invalid": total - valid,
            "by_source": by_source,
        }

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "CustomerDB":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _write_csv(rows: list[sqlite3.Row], columns: list[str], path: str) -> int:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)

    # UTF-8 BOM so Cyrillic/diacritic names open correctly in Excel.
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row[col] for col in columns])
    logger.info("Wrote %d rows to %s", len(rows), path)
    return len(rows)


def export_csv(db: CustomerDB, path: str) -> int:
    """Export all customers (including is_valid) to *path*."""
    return _write_csv(db.all(), _FULL_COLUMNS, path)


def export_final_csv(db: CustomerDB, path: str) -> int:
    """Export only campaign-ready (is_valid=1) customers to *path*."""
    return _write_csv(db.all(only_valid=True), _FINAL_COLUMNS, path)
