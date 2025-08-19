# app/main.py
from fastapi import FastAPI, HTTPException, Query
from datetime import datetime, timedelta, date as date_cls
from typing import Optional
from zoneinfo import ZoneInfo
from sqlalchemy import select
from pydantic import BaseModel
import time as _time

from .db import SessionLocal
from .models import TimeSlot, Court, Venue, Booking, Group, GroupMember
from .booking import login_and_book
from .scraper import parse_slots_dom_for_date  # <-- live (on-demand) parser

app = FastAPI()

# --- Timezone & venue label ---
JST = ZoneInfo("Asia/Tokyo")
VENUE_NAME = "LIV Padel"

# --- Tiny in-memory cache for live fetches ---
_LIVE_CACHE: dict[str, tuple[float, list[dict]]] = {}
LIVE_TTL_SEC = 180  # 3 minutes


class BookRequest(BaseModel):
    login_id: str
    password: str
    booking_url_path: str  # e.g. '/hp/rental_table.php?scd=1&slot=...'


@app.get("/health")
def health():
    return {"status": "ok"}


def _upsert_slots(session, slots: list[dict]):
    """Persist parsed slots (from scraper) into DB."""
    v = session.execute(select(Venue).where(Venue.name == VENUE_NAME)).scalar_one_or_none()
    if not v:
        v = Venue(name=VENUE_NAME, tz="Asia/Tokyo")
        session.add(v)
        session.flush()

    court_ids: dict[str, int] = {}
    for s in slots:
        cname = s["court_name"]
        if cname not in court_ids:
            c = session.execute(
                select(Court).where(Court.venue_id == v.id, Court.name == cname)
            ).scalar_one_or_none()
            if not c:
                c = Court(venue_id=v.id, name=cname)
                session.add(c)
                session.flush()
            court_ids[cname] = c.id

    for s in slots:
        cid = court_ids[s["court_name"]]
        st = datetime.fromisoformat(s["start_ts"])
        en = datetime.fromisoformat(s["end_ts"])
        existing = session.execute(
            select(TimeSlot).where(
                TimeSlot.court_id == cid,
                TimeSlot.start_ts == st,
                TimeSlot.end_ts == en,
            )
        ).scalar_one_or_none()
        if not existing:
            session.add(TimeSlot(court_id=cid, start_ts=st, end_ts=en, status=s["status"]))
        else:
            existing.status = s["status"]


@app.get("/availability")
def availability(
    date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    only: Optional[str] = Query(None, description="Filter by status, e.g. 'open'"),
    source: str = Query("db", description="'db' (default) or 'live'"),
    persist: bool = Query(False, description="If source=live, also write to DB")
):
    # Parse date (default = today in JST)
    try:
        qdate: date_cls = (
            datetime.strptime(date, "%Y-%m-%d").date() if date else datetime.now(JST).date()
        )
    except ValueError:
        raise HTTPException(400, "Invalid date format. Use YYYY-MM-DD")

    # ----- On-demand live scrape -----
    if source == "live":
        key = qdate.isoformat()
        now = _time.time()
        if key in _LIVE_CACHE and now - _LIVE_CACHE[key][0] < LIVE_TTL_SEC:
            slots = _LIVE_CACHE[key][1]
        else:
            parsed = parse_slots_dom_for_date(qdate)  # [{court_name,start_ts,end_ts,status}]
            slots = [{
                "venue": VENUE_NAME,
                "court": s["court_name"],
                "start": datetime.fromisoformat(s["start_ts"]).astimezone(JST).isoformat(),
                "end":   datetime.fromisoformat(s["end_ts"]).astimezone(JST).isoformat(),
                "status": s["status"],
            } for s in parsed]
            _LIVE_CACHE[key] = (now, slots)

            if persist:
                with SessionLocal() as sess:
                    _upsert_slots(sess, parsed)
                    sess.commit()

        if only:
            slots = [s for s in slots if s["status"] == only]
        return {"date": qdate.isoformat(), "source": "live", "slots": slots}

    # ----- DB-backed (cached) path -----
    start = datetime(qdate.year, qdate.month, qdate.day, tzinfo=JST)
    end = start + timedelta(days=1)

    with SessionLocal() as s:
        stmt = (
            select(TimeSlot, Court, Venue)
            .join(Court, TimeSlot.court_id == Court.id)
            .join(Venue, Court.venue_id == Venue.id)
            .where(TimeSlot.start_ts >= start, TimeSlot.start_ts < end)
        )
        rows = s.execute(stmt).all()

        slots = [{
            "venue": venue.name,
            "court": court.name,
            "start": ts.start_ts.astimezone(JST).isoformat(),
            "end": ts.end_ts.astimezone(JST).isoformat(),
            "status": ts.status
        } for ts, court, venue in rows]

        if only:
            slots = [s for s in slots if s["status"] == only]

        return {"date": qdate.isoformat(), "source": "db", "slots": slots}


@app.post("/book")
def book(req: BookRequest):
    ok = login_and_book(req.login_id, req.password, req.booking_url_path)
    if not ok:
        raise HTTPException(409, "Booking failed or slot unavailable.")
    return {"status": "ok"}


class JoinRequest(BaseModel):
    booking_id: int
    user_name: str


@app.post("/join")
def join_group(req: JoinRequest):
    with SessionLocal() as s:
        grp = s.execute(select(Group).where(Group.booking_id == req.booking_id)).scalar_one_or_none()
        if not grp:
            grp = Group(booking_id=req.booking_id, capacity=8)
            s.add(grp)
            s.flush()
        cnt = s.query(GroupMember).filter(
            GroupMember.group_id == grp.id, GroupMember.status == "joined"
        ).count()
        status = "joined" if cnt < grp.capacity else "waitlist"
        gm = GroupMember(group_id=grp.id, user_name=req.user_name, status=status)
        s.add(gm)
        s.commit()
        return {"group_id": grp.id, "member_id": gm.id, "status": status}
