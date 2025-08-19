# app/scraper.py

from playwright.sync_api import sync_playwright
from selectolax.parser import HTMLParser
from dotenv import load_dotenv
from datetime import datetime, timedelta, date as date_cls
from zoneinfo import ZoneInfo
import os, re, unicodedata

load_dotenv()

# ---- Config ----
BASE = os.getenv("LEGACY_BASE", "https://liv.lan.jp/padel")
SCD  = os.getenv("LEGACY_SCD", "1")  # venue/site code; default 1

# The small fixed-left table that holds court names
TABLE_SELECTOR = "table.column_fix"

# Slot width per column when we materialize to API (1 hour per item)
SLOT_MINUTES = 60

# Regex helpers
TIME_RE = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*$")
JP_TIME = re.compile(r"(\d{1,2}):(\d{2})～(\d{1,2}):(\d{2})")

JST = ZoneInfo("Asia/Tokyo")


def _build_day_path(d: date_cls) -> str:
    """Builds the ?day=YYYYMMDD URL path."""
    ymd = d.strftime("%Y%m%d")
    return f"/hp/rental_table.php?scd={SCD}&menu=&day={ymd}"


def fetch_calendar_html(query_path: str = "/hp/rental_table.php?scd=1") -> str:
    """Static HTML fetch (fallback only)."""
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        page = browser.new_page()
        page.goto(f"{BASE}{query_path}", timeout=60000, wait_until="networkidle")
        html = page.content()
        browser.close()
        return html


def fetch_calendar_html_for_date(d: date_cls) -> str:
    """Static HTML fetch for a specific day (fallback only)."""
    return fetch_calendar_html(_build_day_path(d))


# ---------------------------
# Static HTML parser (fallback)
# ---------------------------
def parse_slots(html: str, d: date_cls | None = None) -> list[dict]:
    """
    Parse fixed-left table from static HTML.
    NOTE: The site often renders ○ via CSS, so prefer the DOM parser below.
    Returns: [{ court_name, start_ts, end_ts, status in {open,closed,lesson,other} }]
    """
    tree = HTMLParser(html)
    table = tree.css_first(TABLE_SELECTOR)
    if not table:
        return []

    rows = table.css("tr")
    if not rows:
        return []

    # Header times (may not exist here in practice)
    header_cells = rows[0].css("th,td")
    hours: list[tuple[int, int] | None] = []
    for c in header_cells:
        txt = c.text(strip=True) or ""
        m = TIME_RE.match(txt)
        if not m:
            hours.append(None)
            continue
        h = int(m.group(1))
        mnt = int(m.group(2) or 0)
        hours.append((h, mnt))

    target_date = (d or datetime.now(JST).date())
    out: list[dict] = []

    for r in rows[1:]:
        cells = r.css("th,td")
        if not cells:
            continue

        court = cells[0].text(strip=True)
        if not court:
            continue

        col = 0
        for cell in cells[1:]:
            while col < len(hours) and hours[col] is None:
                col += 1
            if col >= len(hours):
                break

            colspan = int(cell.attributes.get("colspan", "1"))
            raw = cell.text(separator=" ", strip=True) or ""
            compact = _compact_text(raw)

            if compact == "レッスン":
                status = "lesson"
            elif "○" in compact:
                status = "open"
            elif "×" in compact:
                status = "closed"
            elif compact != "":
                status = "other"
            else:
                status = "closed"

            for k in range(colspan):
                idx = col + k
                if idx >= len(hours) or hours[idx] is None:
                    continue
                h, mnt = hours[idx]
                start = datetime(target_date.year, target_date.month, target_date.day, h, mnt, tzinfo=JST)
                end = start + timedelta(minutes=SLOT_MINUTES)
                out.append({
                    "court_name": court,
                    "start_ts": start.isoformat(),
                    "end_ts": end.isoformat(),
                    "status": status
                })
            col += colspan

    return out


# ---------------------------
# DOM parser (recommended)
# ---------------------------
def _compact_text(s: str) -> str:
    """
    Normalize and remove ALL kinds of whitespace (NBSP, ideographic space, zero-width, etc.).
    Returns a compact string used for status decisions.
    """
    if not s:
        return ""
    t = unicodedata.normalize("NFKC", s)
    t = t.replace("\u00A0", "").replace("\u200B", "").replace("\u3000", "")
    t = re.sub(r"\s+", "", t)
    return t


def parse_slots_dom_for_date(d: date_cls) -> list[dict]:
    """
    Load the page for date d and return ALL hour-bucketed slots with status:
      - open   : ○ or onmousedown contains 'reserv_click'
      - closed : × or blank
      - lesson : text exactly 'レッスン'
      - other  : any other non-empty text (e.g., ◆… / イベント / details)
    """
    def build_url(day: date_cls) -> str:
        ymd = day.strftime("%Y%m%d")
        scd = os.getenv("LEGACY_SCD", "1")
        return f"{BASE}/hp/rental_table.php?scd={scd}&menu=&day={ymd}"

    def find_schedule_table(page):
        # Choose the table whose first row has the most hour-like headers (7..22)
        tables = page.locator("table")
        best_i, best_hits = None, 0
        for i in range(tables.count()):
            rows = tables.nth(i).locator("tr")
            if rows.count() == 0:
                continue
            hdr = rows.nth(0).locator("th,td")
            hits = 0
            for j in range(hdr.count()):
                t = (hdr.nth(j).inner_text() or "").strip()
                if TIME_RE.match(t):
                    try:
                        hh = int(t.split(":")[0])
                        if 0 <= hh <= 23:
                            hits += 1
                    except Exception:
                        pass
            if hits > best_hits:
                best_i, best_hits = i, hits
        return tables.nth(best_i) if best_i is not None else None

    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        page = browser.new_page()
        page.goto(build_url(d), timeout=60000, wait_until="networkidle")

        sched = find_schedule_table(page)
        if not sched:
            browser.close()
            return []

        # Court names from fixed-left table (row order mirrors schedule)
        fixed_rows = page.locator(f"{TABLE_SELECTOR} tr")
        court_names: list[str] = []
        for r in range(1, fixed_rows.count()):  # skip header row
            name = (fixed_rows.nth(r).locator("th,td").nth(0).inner_text() or "").strip()
            court_names.append(name)

        # Header hours
        header = sched.locator("tr").nth(0).locator("th,td")
        hours: list[int] = []
        for i in range(header.count()):
            txt = (header.nth(i).inner_text() or "").strip()
            m = TIME_RE.match(txt)
            if m:
                hours.append(int(m.group(1)))
        if not hours:
            browser.close()
            return []

        # Derive sub-column step minutes (≈5) from a probe cell (title + colspan)
        step_minutes = 5
        probe = page.locator('td[title*=":"]').first
        try:
            if probe and probe.count() >= 1:
                ttl = probe.get_attribute("title") or ""
                m = JP_TIME.search(ttl)
                cs = int(probe.get_attribute("colspan") or "1")
                if m and cs > 0:
                    sh, sm, eh, em = map(int, m.groups())
                    dur = (eh * 60 + em) - (sh * 60 + sm)
                    if dur <= 0:
                        dur = 60
                    step_minutes = max(1, round(dur / cs))
                    if step_minutes % 5 != 0:
                        step_minutes = 5
        except Exception:
            step_minutes = 5

        day_start = datetime(d.year, d.month, d.day, hours[0], 0, tzinfo=JST)
        day_end   = datetime(d.year, d.month, d.day, hours[-1] + 1, 0, tzinfo=JST)

        def expand_to_hour_buckets(cell_start: datetime, cell_end: datetime, status: str, court: str):
            out = []
            t = datetime(cell_start.year, cell_start.month, cell_start.day, hours[0], 0, tzinfo=JST)
            while t < day_end:
                slot_start = t
                slot_end = t + timedelta(minutes=SLOT_MINUTES)
                if (cell_start < slot_end) and (cell_end > slot_start):
                    out.append({
                        "court_name": court,
                        "start_ts": slot_start.isoformat(),
                        "end_ts": slot_end.isoformat(),
                        "status": status
                    })
                t += timedelta(minutes=SLOT_MINUTES)
            return out

        results: list[dict] = []
        rows = sched.locator("tr")

        for r in range(1, rows.count()):  # skip header row
            row = rows.nth(r)
            court = court_names[r-1] if 0 <= (r-1) < len(court_names) else \
                    (row.locator("th,td").nth(0).inner_text() or "").strip()

            cells = row.locator("td")
            offset_min = 0  # minutes from day_start across sub-columns

            for i in range(cells.count()):
                cell = cells.nth(i)
                try:
                    colspan = int(cell.get_attribute("colspan") or "1")
                except Exception:
                    colspan = 1

                txt_raw = (cell.inner_text() or "")
                compact = _compact_text(txt_raw)
                onmd = cell.get_attribute("onmousedown") or ""
                title = cell.get_attribute("title") or ""
                cid   = cell.get_attribute("id") or ""

                # default time from grid math
                cell_start = day_start + timedelta(minutes=offset_min)
                cell_end   = cell_start + timedelta(minutes=colspan * step_minutes)

                # prefer explicit times if present
                m = JP_TIME.search(title)
                if m:
                    sh, sm, eh, em = map(int, m.groups())
                    cell_start = datetime(d.year, d.month, d.day, sh, sm, tzinfo=JST)
                    cell_end   = datetime(d.year, d.month, d.day, eh, em, tzinfo=JST)
                else:
                    m2 = re.search(r"\d{4}-\d{2}-\d{2}_(\d{2}:\d{2})_(\d{2}:\d{2})", cid)
                    if m2:
                        sh, sm = map(int, m2.group(1).split(":"))
                        eh, em = map(int, m2.group(2).split(":"))
                        cell_start = datetime(d.year, d.month, d.day, sh, sm, tzinfo=JST)
                        cell_end   = datetime(d.year, d.month, d.day, eh, em, tzinfo=JST)

                # Status (robust blank detection)
                if compact == "レッスン":
                    status = "lesson"
                elif ("reserv_click" in onmd) or ("○" in compact):
                    status = "open"
                elif "×" in compact:
                    status = "closed"
                elif compact == "":
                    status = "closed"
                else:
                    status = "other"

                results.extend(expand_to_hour_buckets(cell_start, cell_end, status, court))

                offset_min += colspan * step_minutes

        browser.close()
        return results
