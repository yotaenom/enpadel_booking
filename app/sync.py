from .scraper import fetch_calendar_html, parse_slots
from .db import SessionLocal
from .models import Venue, Court, TimeSlot
from sqlalchemy import select
from datetime import datetime, date

def upsert_availability(session, parsed_slots, venue_name="LIV Padel"):
    # Ensure venue & courts exist
    venue = session.execute(select(Venue).where(Venue.name==venue_name)).scalar_one_or_none()
    if not venue:
        venue = Venue(name=venue_name, tz="Asia/Tokyo")
        session.add(venue); session.flush()
    court_map = {}
    for s in parsed_slots:
        cname = s["court_name"]
        if cname not in court_map:
            court = session.execute(select(Court).where(Court.venue_id==venue.id, Court.name==cname)).scalar_one_or_none()
            if not court:
                court = Court(venue_id=venue.id, name=cname)
                session.add(court); session.flush()
            court_map[cname] = court.id
    # Upsert slots (simple approach; real system should diff)
    for s in parsed_slots:
        court_id = court_map[s["court_name"]]
        start_ts = datetime.fromisoformat(s["start_ts"])
        end_ts = datetime.fromisoformat(s["end_ts"])
        existing = session.execute(select(TimeSlot).where(
            TimeSlot.court_id==court_id,
            TimeSlot.start_ts==start_ts,
            TimeSlot.end_ts==end_ts
        )).scalar_one_or_none()
        if not existing:
            session.add(TimeSlot(court_id=court_id, start_ts=start_ts, end_ts=end_ts, status=s["status"]))
        else:
            existing.status = s["status"]

def main():
    html = fetch_calendar_html()
    slots = parse_slots(html)
    with SessionLocal() as s:
        upsert_availability(s, slots)
        s.commit()
    print(f"Imported {len(slots)} slots.")

if __name__ == "__main__":
    main()
