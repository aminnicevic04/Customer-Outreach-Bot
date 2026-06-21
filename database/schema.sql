-- Unique customers extracted from chat exports.
-- The normalised phone is the natural key (UNIQUE), giving de-duplication via
-- INSERT OR IGNORE. is_valid marks whether a row is campaign-ready.

CREATE TABLE IF NOT EXISTS customers (
    customer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    phone       TEXT    NOT NULL UNIQUE,
    source      TEXT    NOT NULL DEFAULT 'whatsapp',
    is_valid    INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_customers_phone ON customers (phone);
CREATE INDEX IF NOT EXISTS idx_customers_is_valid ON customers (is_valid);
