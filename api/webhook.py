"""WhatsApp Cloud API webhook receiver — the delivery-truth half of the campaign.

The Cloud API only tells the sender a message was accepted (HTTP 200 + wamid).
The real status — sent -> delivered -> read (or failed) — arrives here as
asynchronous callbacks keyed by wamid. Inbound customer replies are captured too.

Endpoints: GET/POST /webhook (Meta verify + events), GET /health, GET /stats.
Run: uvicorn api.webhook:app --host 0.0.0.0 --port 8000
"""

import csv
import hashlib
import hmac
import json
import logging
import os
import sqlite3
from datetime import datetime, timezone

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response

load_dotenv()
logger = logging.getLogger("webhook")

VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "").strip()
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()

DB_PATH = os.getenv("STATUS_DB", "database/statuses.db")
EVENTS_CSV = os.getenv("WEBHOOK_EVENTS_CSV", "exports/webhook_events.csv")
STATUSES_CSV = os.getenv("MESSAGE_STATUSES_CSV", "exports/message_statuses.csv")

_STATUS_COLUMNS = [
    "wamid", "recipient", "status", "timestamp",
    "conversation_id", "error_code", "error_title", "received_at",
]
_EVENT_COLUMNS = [
    "received_at", "event_type", "wamid", "contact", "status", "detail",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _epoch_to_iso(ts: str | None) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat(timespec="seconds")
    except (ValueError, TypeError):
        return ts


class WebhookStore:
    """Persists webhook events to SQLite and append-only CSV mirrors."""

    def __init__(self, db_path: str, events_csv: str, statuses_csv: str):
        self.db_path = db_path
        self.events_csv = events_csv
        self.statuses_csv = statuses_csv
        for path in (db_path, events_csv, statuses_csv):
            parent = os.path.dirname(os.path.abspath(path))
            os.makedirs(parent, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS message_statuses (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    wamid           TEXT,
                    recipient       TEXT,
                    status          TEXT,
                    timestamp       TEXT,
                    conversation_id TEXT,
                    error_code      TEXT,
                    error_title     TEXT,
                    received_at     TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_status_wamid ON message_statuses (wamid);

                CREATE TABLE IF NOT EXISTS inbound_messages (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    wamid       TEXT,
                    from_number TEXT,
                    msg_type    TEXT,
                    text        TEXT,
                    timestamp   TEXT,
                    received_at TEXT
                );

                CREATE TABLE IF NOT EXISTS webhook_events (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    received_at TEXT,
                    event_type  TEXT,
                    wamid       TEXT,
                    contact     TEXT,
                    payload     TEXT
                );
                """
            )

    @staticmethod
    def _append_csv(path: str, columns: list[str], row: dict) -> None:
        is_new = not os.path.exists(path) or os.path.getsize(path) == 0
        with open(path, "a", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=columns)
            if is_new:
                writer.writeheader()
            writer.writerow({k: row.get(k, "") for k in columns})

    def save_status(self, row: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO message_statuses "
                "(wamid, recipient, status, timestamp, conversation_id, "
                " error_code, error_title, received_at) "
                "VALUES (:wamid, :recipient, :status, :timestamp, :conversation_id, "
                ":error_code, :error_title, :received_at)",
                row,
            )
        self._append_csv(self.statuses_csv, _STATUS_COLUMNS, row)
        self._record_event(
            event_type="status", wamid=row["wamid"], contact=row["recipient"],
            status=row["status"],
            detail=row.get("error_title") or row.get("conversation_id") or "",
            payload=row,
        )

    def save_inbound(self, row: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO inbound_messages "
                "(wamid, from_number, msg_type, text, timestamp, received_at) "
                "VALUES (:wamid, :from_number, :msg_type, :text, :timestamp, :received_at)",
                row,
            )
        self._record_event(
            event_type="inbound", wamid=row["wamid"], contact=row["from_number"],
            status="received", detail=(row.get("text") or row.get("msg_type") or ""),
            payload=row,
        )

    def _record_event(self, event_type, wamid, contact, status, detail, payload) -> None:
        received_at = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO webhook_events (received_at, event_type, wamid, contact, payload) "
                "VALUES (?, ?, ?, ?, ?)",
                (received_at, event_type, wamid, contact, json.dumps(payload, ensure_ascii=False)),
            )
        self._append_csv(
            self.events_csv, _EVENT_COLUMNS,
            {
                "received_at": received_at, "event_type": event_type, "wamid": wamid,
                "contact": contact, "status": status, "detail": detail,
            },
        )

    def counts(self) -> dict:
        with self._connect() as conn:
            statuses = {
                r["status"]: r["n"]
                for r in conn.execute(
                    "SELECT status, COUNT(*) n FROM message_statuses GROUP BY status"
                )
            }
            inbound = conn.execute("SELECT COUNT(*) FROM inbound_messages").fetchone()[0]
            events = conn.execute("SELECT COUNT(*) FROM webhook_events").fetchone()[0]
        return {"statuses": statuses, "inbound": inbound, "events": events}


store = WebhookStore(DB_PATH, EVENTS_CSV, STATUSES_CSV)
app = FastAPI(title="customer-bot webhook")


def _valid_signature(raw_body: bytes, signature_header: str | None) -> bool:
    # With no secret configured we can't validate, so accept (and the handler warns).
    if not WEBHOOK_SECRET:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(WEBHOOK_SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
    received = signature_header.split("=", 1)[1]
    return hmac.compare_digest(expected, received)


@app.get("/webhook")
async def verify(request: Request):
    """Meta verification handshake — echo hub.challenge when the token matches."""
    params = request.query_params
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge", "")

    if mode == "subscribe" and token and token == VERIFY_TOKEN:
        logger.info("Webhook verified successfully")
        return Response(content=challenge, media_type="text/plain")
    logger.warning("Webhook verification failed (mode=%s)", mode)
    return Response(content="verification failed", status_code=403)


@app.post("/webhook")
async def receive(request: Request):
    raw = await request.body()
    if not _valid_signature(raw, request.headers.get("X-Hub-Signature-256")):
        logger.warning("Rejected webhook POST: invalid signature")
        return Response(content="invalid signature", status_code=403)

    try:
        body = json.loads(raw or b"{}")
    except json.JSONDecodeError:
        logger.error("Webhook POST with non-JSON body")
        return Response(content="bad request", status_code=400)

    _process(body)
    # Acknowledge immediately; Meta retries on non-200.
    return Response(content="EVENT_RECEIVED", status_code=200)


def _process(body: dict) -> None:
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})

            for status in value.get("statuses", []):
                errors = status.get("errors") or [{}]
                err = errors[0] if errors else {}
                row = {
                    "wamid": status.get("id", ""),
                    "recipient": status.get("recipient_id", ""),
                    "status": status.get("status", ""),
                    "timestamp": _epoch_to_iso(status.get("timestamp")),
                    "conversation_id": (status.get("conversation") or {}).get("id", ""),
                    "error_code": str(err.get("code", "")) if err else "",
                    "error_title": err.get("title", "") if err else "",
                    "received_at": _utc_now(),
                }
                logger.info("status %s -> %s (%s)", row["wamid"], row["status"], row["recipient"])
                store.save_status(row)

            for message in value.get("messages", []):
                text = ""
                if message.get("type") == "text":
                    text = (message.get("text") or {}).get("body", "")
                row = {
                    "wamid": message.get("id", ""),
                    "from_number": message.get("from", ""),
                    "msg_type": message.get("type", ""),
                    "text": text,
                    "timestamp": _epoch_to_iso(message.get("timestamp")),
                    "received_at": _utc_now(),
                }
                logger.info("inbound from %s (%s)", row["from_number"], row["msg_type"])
                store.save_inbound(row)


@app.get("/health")
async def health():
    return {"ok": True, "verify_token_set": bool(VERIFY_TOKEN)}


@app.get("/stats")
async def stats():
    return store.counts()
