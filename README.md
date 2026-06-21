  # customer-outreach-bot

![Python](https://img.shields.io/badge/Python-3.10+-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![WhatsApp Cloud API](https://img.shields.io/badge/API-WhatsApp%20Cloud-25D366)

  A toolkit for running **WhatsApp Cloud API** messaging campaigns end to
  end:

  1. **Extract** unique customers (name + phone) from a WhatsApp chat export.
  2. **Send** an approved message template in small, controlled waves.
  3. **Track** real delivery (sent / delivered / read / failed) via a webhook.
  4. **Reconcile** what the API accepted against what was actually delivered.

  It is built to be **safe by default** — limits, dry-runs, de-duplication and
  quality-based stop guards are first-class, because bulk messaging on a new
  number is easy to get throttled or banned.

  > The extraction pipeline (`parser/`, `database/`, `utils/`) uses the Python
  > standard library only. The senders and webhook need a few dependencies (see
  > [Requirements](#requirements)).

  --- 

## Use cases

- Import customers from WhatsApp exports
- Send approved WhatsApp templates
- Run messaging campaigns in controlled waves
- Monitor delivery statuses through webhooks
- Reconcile accepted vs delivered messages
- Safely scale new WhatsApp numbers

  ---

  ## Features

  - **WhatsApp export parser** — multi-line aware, skips system/media noise.
  - **Serbian phone normalisation** to canonical `+381XXXXXXXX`, with de-duplication.
  - **SQLite storage** + two CSV exports (full audit list and clean campaign list).
  - **Template sender** for hand-picked numbers (the careful pre-bulk step).
  - **Wave sender** — small batches with a webhook-driven safety guard that halts
    on rising failures or quality throttling (error `131049`).
  - **Webhook receiver** (FastAPI) that records delivery statuses and inbound replies.
  - **Reconciliation** that joins accepted sends against delivery truth by `wamid`.
  - **Dry-run mode** everywhere, so you can rehearse without sending anything.

  ---

  ## Requirements

  - Python 3.10+
  - A Meta / WhatsApp Business app with the **Cloud API** enabled, a **phone
    number id**, and an **access token**.
  - For the senders/webhook: the packages in [`requirements.txt`](requirements.txt)
    (`requests`, `python-dotenv`, `fastapi`, `uvicorn`).

  ---

  ## Installation

  ```bash
  git clone https://github.com/aminnicevic04/Customer-Outreach-Bot.git
  cd customer-outreach-bot

  python3 -m venv .venv
  source .venv/bin/activate        # Windows: .venv\Scripts\activate

  pip install -r requirements.txt

  cp .env.example .env             # then edit .env with your real values
  ```

  ---

  ## Environment variables

  Copy `.env.example` to `.env` and fill it in. `.env` is gitignored and must
  never be committed.

  | Variable                 | Required | Description                                                        |
  |--------------------------|----------|--------------------------------------------------------------------|
  | `WHATSAPP_TOKEN`         | yes      | Cloud API access token (a System User token is recommended).       |
  | `PHONE_NUMBER_ID`        | yes      | The Cloud API phone number id (the sender).                        |
  | `TEST_PHONE`             | for test | Recipient used by `sender/test_send.py`, e.g. `+381641234567`.     |
  | `WHATSAPP_DRY_RUN`       | no       | `1`/`true` logs payloads instead of calling the API.               |
  | `WHATSAPP_TEMPLATE`      | no       | Template name used by the senders (default `trex_invite`).         |
  | `WHATSAPP_TEMPLATE_LANG` | no       | Template language code (default `en`).                             |
  | `VERIFY_TOKEN`           | webhook  | A string you invent; paste the same value into Meta's webhook config. |
  | `WEBHOOK_SECRET`         | no       | Meta App Secret; if set, the webhook validates `X-Hub-Signature-256`. |

  ---

  ## Quick start: extract customers

  A small, fake `exports/sample_chat.txt` is included so you can try the pipeline
  without any real data:

  ```bash
  python3 main.py --input exports/sample_chat.txt
  ```

  This writes `exports/customers.csv` (full audit list) and
  `exports/final_customers.csv` (clean, campaign-ready contacts), and prints a
  summary. To run on a real export, point `--input` at your own file.

  Input message → output row:

  ```
  Petar Petrović          ->   Petar Petrović, +381641234567
  Ulica Slobode 12
  21000 Novi Sad
  0641234567
  ```

  `python3 main.py --help` lists all flags (`--db`, `--csv`, `--final-csv`,
  `--source`, `-v`).

  ---

  ## Send a test template message

  Send the configured template to one or more explicit numbers. Always rehearse
  with `--dry-run` first:

  ```bash
  # dry-run (no API call) — prints the exact payload
  python3 -m sender.template_sender --phones "+381641234567" --dry-run

  # real send
  python3 -m sender.template_sender --phones "+381641234567" --name "Petar"
  ```

  To send a plain text message to `TEST_PHONE` (useful to confirm credentials):

  ```bash
  python3 -m sender.test_send --dry-run
  python3 -m sender.test_send
  ```

  ---

  ## Run the webhook locally

  The webhook records delivery statuses and inbound replies into
  `database/statuses.db` and the `exports/*.csv` mirrors.

  ```bash
  uvicorn api.webhook:app --host 0.0.0.0 --port 8000
  ```

  Check it is up:

  ```bash
  curl localhost:8000/health
  curl localhost:8000/stats
  ```

  ### Expose it publicly (cloudflared / ngrok)

  Meta must reach your webhook over HTTPS, so tunnel your local port:

  ```bash
  # cloudflared
  cloudflared tunnel --url http://localhost:8000

  # or ngrok
  ngrok http 8000
  ```

  Either prints a public `https://…` URL. Your webhook endpoint is that URL plus
  `/webhook`.

  ### Configure the Meta webhook

  1. In the Meta App dashboard: **WhatsApp → Configuration → Webhook → Edit**.
  2. **Callback URL**: `https://<your-tunnel-domain>/webhook`
  3. **Verify token**: the exact value of `VERIFY_TOKEN` from your `.env`.
  4. Click **Verify and save** — Meta calls `GET /webhook`; the app echoes the
    challenge when the token matches.
  5. Under **Webhook fields**, subscribe to **messages** (this delivers both
    status callbacks and inbound messages).

  For production, also set `WEBHOOK_SECRET` to your Meta **App Secret** so each
  POST's `X-Hub-Signature-256` signature is validated.

  ---

  ## Send controlled waves

  Waves are the recommended way to message a list. Each wave sends a small batch,
  logs every attempt, and **stops on the first API error** or when the safety
  guard trips. Run the webhook first so delivery data can feed the guard.

  ```bash
  # rehearse a wave of 20 (no API calls, no files written)
  python3 -m sender.wave_sender --dry-run

  # send a real wave: rows 1..20 of exports/final_customers.csv
  python3 -m sender.wave_sender --start-row 1 --limit 20

  # the next wave (after the 24h window allows it): rows 21..40
  python3 -m sender.wave_sender --start-row 21 --limit 20
  ```

  Tune the guard with `--max-fail-rate` (default `0.25`) and `--max-131049`
  (default `3`).

  > There is also `sender.batch_sender` (a sent-log–based sender with `--all`).
  > Prefer `wave_sender` for new numbers — it adds the delivery safety guard.

  ---

  ## Reconcile accepted vs delivered/read/failed

  The API only confirms a send was **accepted** (HTTP 200 + `wamid`). Real
  delivery truth comes from the webhook. Reconcile the two by `wamid`:

  ```bash
  python3 -m sender.reconcile_wave
  ```

  This joins `exports/wave_accepted.csv` with `exports/message_statuses.csv` and
  writes `exports/wave_report.csv`, with a summary like:

  ```
  Accepted (200+wamid) : 20
  read                 : 11
  delivered            : 6
  sent                 : 1
  failed               : 1
  pending (no webhook) : 1
  ```

  A message with no webhook status yet is reported as `pending`, so the totals
  always reconcile: `accepted == read + delivered + sent + failed + pending`.

  ---

  ## Safety notes (read before bulk messaging)

  - **Conversation cap**: a new number is limited to **250 business-initiated
    conversations per rolling 24h**. The tier rises (1k, 10k, unlimited) as your
    number maintains a good quality rating. Don't try to outrun the cap.
  - **Quality rating**: blocks, reports and ignored messages lower your quality
    rating and can get your number throttled or restricted. Only message people
    who expect to hear from you, and use approved templates.
  - **Error `131049`** ("not delivered to maintain healthy ecosystem engagement")
    is an early warning to slow down — the wave sender stops when it sees too many.
  - **Accepted ≠ delivered.** Always reconcile against the webhook before assuming
    a wave landed.
  - **Dry-run first.** Every sender supports `--dry-run`; use it to verify
    payloads and counts before a real send.

  This tool does not bypass any WhatsApp limit or policy — it helps you stay
  within them.

  ---

  ## Project structure

  ```
  customer-bot/
  ├── main.py                     # extraction pipeline CLI
  ├── parser/
  │   ├── whatsapp_parser.py      # raw export text -> Message objects (streaming)
  │   └── customer_parser.py      # Message -> Customer (name, phone, source, is_valid)
  ├── database/
  │   ├── schema.sql              # customers table + indexes
  │   └── db.py                   # storage layer, stats, CSV exports
  ├── utils/
  │   ├── phone.py                # Serbian phone recognition / normalisation
  │   ├── text.py                 # cleaning + name heuristics
  │   └── validation.py           # campaign validity (is_valid)
  ├── sender/
  │   ├── whatsapp_sender.py      # Cloud API client (text)
  │   ├── template_sender.py      # send a template to explicit numbers
  │   ├── wave_sender.py          # controlled waves + safety guard
  │   ├── batch_sender.py         # sent-log CSV batch sender
  │   ├── reconcile_wave.py       # accepted vs delivered reconciliation
  │   └── test_send.py            # one-off text send to TEST_PHONE
  ├── api/
  │   └── webhook.py              # FastAPI webhook receiver (delivery + inbound)
  ├── exports/
  │   └── sample_chat.txt         # tiny fake export for trying the pipeline
  ├── .env.example
  ├── requirements.txt
  └── README.md
  ```

  Generated data (`exports/*.csv`, `database/*.db`, your real `chat.txt`) is
  gitignored — keep real customer data out of the repository.

  ---

## Architecture

WhatsApp Export
       ↓
Parser
       ↓
SQLite + CSV
       ↓
Wave Sender
       ↓
WhatsApp Cloud API
       ↓
Webhook
       ↓
Delivery Status DB
       ↓
Reconciliation  