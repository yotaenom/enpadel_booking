# app/sync_range.py
from datetime import date, timedelta, datetime
import time
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Venue, Court, TimeSlot
from app.scraper import parse_slots_dom_for_date

VENUE_NAME = "LIV Padel"
SLEEP_BETWEEN_DAYS = 1.2  # be polite

def upsert_availability(session, parsed_slots, venue_name=VENUE_NAME):
    v = session.execute(select(Venue).where(Venue.name==venue_name)).scalar_one_or_none()
    if not v:
        v = Venue(name=venue_name, tz="Asia/Tokyo"); session.add(v); session.flush()
    court_ids = {}
    for s in parsed_slots:
        cname = s["court_name"]
        if cname not in court_ids:
            c = session.execute(select(Court).where(Court.venue_id==v.id, Court.name==cname)).scalar_one_or_none()
            if not c:
                c = Court(venue_id=v.id, name=cname); session.add(c); session.flush()
            court_ids[cname] = c.id
    for s in parsed_slots:
        cid = court_ids[s["court_name"]]
        st = datetime.fromisoformat(s["start_ts"]); en = datetime.fromisoformat(s["end_ts"])
        ex = session.execute(select(TimeSlot).where(
            TimeSlot.court_id==cid, TimeSlot.start_ts==st, TimeSlot.end_ts==en
        )).scalar_one_or_none()
        if not ex:
            session.add(TimeSlot(court_id=cid, start_ts=st, end_ts=en, status=s["status"]))
        else:
            ex.status = s["status"]

def sync_range(start: date, end: date):
    total = 0
    with SessionLocal() as s:
        d = start
        while d <= end:
            slots = parse_slots_dom_for_date(d)
            upsert_availability(s, slots); s.commit()
            total += len(slots)
            print(f"{d}: {len(slots)} slots (cum {total})")
            time.sleep(SLEEP_BETWEEN_DAYS)
            d += timedelta(days=1)
    print(f"Done. Imported {total} slots.")

if __name__ == "__main__":
    start = date.today()
    end = start + timedelta(days=59)   # next ~60 days
    sync_range(start, end)
