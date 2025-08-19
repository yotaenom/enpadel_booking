# Padel Booking MVP (prototype)

Minimal scraper + API to mirror padel court availability and (later) trigger bookings.
This is **just a prototype**.

## Quickstart

1) **Python 3.11+** recommended.

2) **Install deps & browsers (once):**
```bash
pip install -r requirements.txt
python -m playwright install
```

3) **Create `.env`:**
```bash
touch .env
# Example values:
# DB_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/enpadel
# LEGACY_BASE=https://liv.lan.jp/padel
# LEGACY_SCD=1
```

4) **Start Postgres** (via Docker) **and create tables**:
```bash
docker compose up -d
python -m app.create_tables
```

5) **Run the API:**
```bash
uvicorn app.main:app --reload
```

6) **Test endpoints:**
- Health:  
  `http://127.0.0.1:8000/health`

- **On-demand live availability** (scrapes the website now):  
  `http://127.0.0.1:8000/availability?date=2025-08-24&source=live`  
  Optional filters:  
  `&only=open` (or `closed`, `lesson`, `other`)  
  Persist to DB as you fetch:  
  `&persist=true`

- **From DB** (if you’ve persisted that date):  
  `http://127.0.0.1:8000/availability?date=2025-08-24`

> Status values: `open` (○), `closed` (× or blank), `lesson` (レッスン), `other` (events/notes).

## Optional: bulk import

If you want to pre-fill the DB for a range (slower; not required for demo):
```bash
python -m app.sync_range     # imports next ~60 days (polite rate)
```
or legacy one-day sync:
```bash
python -m app.sync
```

## Booking (stub)

`app/booking.py` contains a login+book flow skeleton. Fill selectors after inspecting the site
with Playwright Inspector, then call the `/book/...` endpoint(s).

## Troubleshooting

- **BrowserType.launch error / executable not found**  
  Run: `python -m playwright install` (or `... install firefox`).

- **Live endpoint returns empty**  
  Re-check the date exists on the site, and that Playwright can launch. Use `--reload` logs.

- **DB endpoint returns empty**  
  You haven’t persisted that date. Call live with `&persist=true` first, or run `sync_range`.

## Notes

- `app/scraper.py` contains a DOM parser tuned for this venue’s table (colspan, 5-min sub-columns, etc.).
- This prototype avoids queues/locks. For real usage, add a job runner + dedupe/locking.
- Please be considerate with scraping frequency.
