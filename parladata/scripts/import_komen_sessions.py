"""Import archived council announcements, agendas and source links for Komen.

The snapshots contain proposed agendas and decisions verified against minutes.
Run from Parladata:
    python manage.py shell -c 'from scripts.import_komen_sessions import main; main()'
"""

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.db import transaction

from parladata.models import AgendaItem, Ballot, Link, Motion, Organization, Session, Vote
from parladata.models.common import Mandate

ZONE = ZoneInfo("Europe/Ljubljana")
SOURCE_TAG = "komen-session-source"
CURRENT_SESSION_ID = "2026120813101403"
CURRENT_SOURCES = [
    {
        "name": "Uradna objava in gradivo za sejo",
        "note": "Sklic, dnevni red in gradivo",
        "url": "https://www.komen.si/novice/seje-obcinskega-sveta/2026120813101403/1-redna-konstitutitvna-seja-obcinskega-sveta-obcine-komen-17-12-2026-s-pricetkom-ob-17-uri/",
    },
    {
        "name": "Sklic 1. konstitutivne seje (PDF)",
        "note": "Sklic in dnevni red",
        "url": "https://www.komen.si/mma/Sklic_1._redne__konstitutitvne__seje_17.12.2026.pdf/2026120813092783/?m=1796731767",
    },
    {
        "name": "Akt o izidu volitev v občinski svet (PDF)",
        "agenda_order": 2,
        "note": "Volilni akt; ni zapisnik seje",
        "url": "https://www.komen.si/mma/Akt_-_OS.pdf/2026120813093829/?m=1796731778",
    },
    {
        "name": "Akt o izidu volitev župana (PDF)",
        "agenda_order": 2,
        "note": "Volilni akt; ni zapisnik seje",
        "url": "https://www.komen.si/mma/Akt_-___upan.pdf/2026120813094836/?m=1796731788",
    },
]


def add_sources(session, sources):
    created = 0
    for source in sources:
        url = urlsplit(source["url"])
        if url.scheme != "https" or url.netloc != "www.komen.si":
            raise ValueError(f"Not an official Komen source: {source['url']}")
        link, was_created = Link.objects.get_or_create(
            session=session,
            url=source["url"],
            defaults={"name": source["name"], "note": source["note"]},
        )
        link.tags.add(SOURCE_TAG)
        if agenda_order := source.get("agenda_order"):
            agenda_item = session.agenda_items.get(order=agenda_order)
            if link.agenda_item_id != agenda_item.pk:
                link.agenda_item = agenda_item
                link.save(update_fields=["agenda_item", "updated_at"])
        created += was_created
    return created


def local_time(value):
    return datetime.fromisoformat(value).replace(tzinfo=ZONE)


def as_local_time(value):
    return value.astimezone(ZONE) if value.tzinfo else value.replace(tzinfo=ZONE)


def add_recorded_vote(session, entry, end):
    if not end or entry["source"] not in session.links.values_list("url", flat=True):
        raise ValueError(f"Missing minutes or closing time for {session.gov_id}")
    agenda_item = session.agenda_items.get(order=entry["agenda_order"])
    if not agenda_item.text:
        agenda_item.text = entry["minutes"]
        agenda_item.save(update_fields=["text", "updated_at"])
    motion, _ = Motion.objects.get_or_create(
        session=session,
        gov_id=f"komen-{session.gov_id}-{entry['agenda_order']}",
        defaults={
            "title": entry["title"],
            "text": entry["motion"],
            "datetime": session.start_time,
            "result": entry["passed"],
        },
    )
    motion.agenda_items.add(agenda_item)
    vote, created = Vote.objects.get_or_create(
        motion=motion,
        defaults={
            "name": entry["title"],
            "timestamp": end,
            "result": entry["passed"],
        },
    )
    if created:
        # The minutes publish totals only. Do not assign ballots or infer absences.
        Ballot.objects.bulk_create(
            [
                Ballot(vote=vote, option=option)
                for option in ("for", "against")
                for _ in range(entry[option])
            ]
        )
    return created


def add_minutes_review(session, review):
    source = review["source"]
    source_session_id = review.get("source_session_gov_id", session.gov_id)
    if not Link.objects.filter(
        url=source,
        note="Objavljeni zapisnik",
        session__gov_id=source_session_id,
        session__mandate=session.mandate,
    ).exists() or not session.links.filter(url=source).exists():
        raise ValueError(f"Missing official minutes for {session.gov_id}")

    agenda_items = {item.order: item for item in session.agenda_items.all()}
    summaries = defaultdict(list)
    for order, text in review.get("agenda_notes", {}).items():
        summaries[int(order)].append(text)
    numbers = set()
    votes_added = 0
    for decision in review["decisions"]:
        number = decision["number"]
        if number in numbers:
            raise ValueError(f"Duplicate decision {number} for {session.gov_id}")
        numbers.add(number)
        order = decision["agenda_order"]
        item = agenda_items[order]
        minutes_number = decision.get("minutes_number", number)
        label = f"Sklep {minutes_number}" if session.classification != "irregular" else "Sklep"
        title = f"{label}: {decision['title']}"
        tally = decision["tally"]
        if not tally or not tally.keys() <= {"for", "against", "abstain"} or any(
            type(n) is not int or n < 0 for n in tally.values()
        ):
            raise ValueError(f"Invalid tally for {session.gov_id}, decision {number}")

        tally_text = ", ".join(
            f"{tally[option]} {label}"
            for option, label in (("for", "za"), ("against", "proti"), ("abstain", "vzdržanih"))
            if option in tally
        )
        result = "Sprejeto" if decision["passed"] else "Ni sprejeto"
        summaries[order].append(
            f"**{title} (točka {decision['minutes_order']} v zapisniku)** — "
            f"{result}; {tally_text}. {decision['summary']}"
        )
        motion, _ = Motion.objects.get_or_create(
            session=session,
            gov_id=f"komen-{session.gov_id}-decision-{number}",
            defaults={
                "title": title,
                "summary": decision["summary"],
                "text": decision["summary"],
                "result": decision["passed"],
            },
        )
        if not decision.get("added_to_agenda"):
            motion.agenda_items.add(item)
        Link.objects.get_or_create(
            motion=motion, url=source, defaults={"name": "Uradni zapisnik seje"}
        )
        if extra_source := decision.get("source"):
            if not session.links.filter(url=extra_source).exists():
                raise ValueError(f"Missing linked source for decision {number}")
            Link.objects.get_or_create(
                motion=motion, url=extra_source, defaults={"name": "Dodatni vir za sklep"}
            )
        if decision.get("partial_tally"):
            # Vote cards would display unreported options as zero. Keep the
            # reported figures in the minutes summary only.
            continue
        if decision.get("shared_vote"):
            continue
        if not {"for", "against"} <= tally.keys():
            raise ValueError(f"Incomplete tally for {session.gov_id}, decision {number}")
        vote, created = Vote.objects.get_or_create(
            motion=motion,
            defaults={
                "name": decision.get("vote_title", title),
                # This keeps the session date for serializers which require a
                # timestamp; the exact times of individual votes aren't known.
                "timestamp": (
                    session.end_time if session.classification == "correspondent"
                    else session.start_time
                ),
                "result": decision["passed"],
            },
        )
        if created:
            Ballot.objects.bulk_create(
                [
                    Ballot(vote=vote, option=option)
                    for option, count in tally.items()
                    for _ in range(count)
                ]
            )
            votes_added += 1

    for order, texts in summaries.items():
        item = agenda_items[order]
        if not item.text:
            item.text = "\n\n".join(texts)
            item.save(update_fields=["text", "updated_at"])
    return votes_added


def add_minutes_attendance(session, record):
    if not session.links.filter(url=record["source"], note="Objavljeni zapisnik").exists():
        raise ValueError(f"Missing official attendance source for {session.gov_id}")
    names = record.get("opening_present", [])
    absent = record.get("absent", [])
    if len(set(names + absent)) != len(names + absent) or (
        names and len(names) != record.get("opening_count")
    ):
        raise ValueError(f"Inconsistent attendance for {session.gov_id}")
    if session.minutes_attendance is None:
        session.minutes_attendance = record
        session.save(update_fields=["minutes_attendance", "updated_at"])
        return True
    return False


@transaction.atomic
def import_sessions(entries, reviews=None, attendance=None):
    reviews = reviews or {}
    attendance = attendance or {}
    known_ids = {entry["gov_id"] for entry in entries}
    if (reviews.keys() | attendance.keys()) - known_ids:
        raise ValueError("Minutes data for a session outside the snapshot")
    council = Organization.objects.get(
        latest_name="Občinski svet Občine Komen", classification="house"
    )
    mandate = Mandate.objects.get(description="Občina Komen 2022–2026")
    beginning = as_local_time(mandate.beginning)
    ending = as_local_time(mandate.ending)
    stats = dict(sessions=0, agenda_items=0, links=0, aggregate_votes=0, attendance=0)
    for entry in entries:
        start = local_time(entry["start"])
        end = local_time(entry["end"]) if entry.get("end") else None
        if not (beginning <= start <= ending):
            raise ValueError(f"Session outside mandate: {entry['gov_id']}")
        if end and not (start <= end <= ending):
            raise ValueError(f"Invalid end date: {entry['gov_id']}")
        session, created = Session.objects.get_or_create(
            mandate=mandate,
            gov_id=entry["gov_id"],
            defaults={
                "name": entry["name"],
                "classification": entry["kind"],
                "start_time": start,
                "end_time": end,
                "in_review": not entry["has_minutes_link"],
            },
        )
        stats["sessions"] += created
        session.organizations.add(council)
        for order, title in enumerate(entry["agenda"], start=1):
            _, created = AgendaItem.objects.get_or_create(
                session=session, order=order, defaults={"name": title}
            )
            stats["agenda_items"] += created
        stats["links"] += add_sources(session, entry["sources"])
        if recorded_vote := entry.get("recorded_vote"):
            stats["aggregate_votes"] += add_recorded_vote(
                session, recorded_vote, end
            )

        if record := attendance.get(entry["gov_id"]):
            stats["attendance"] += add_minutes_attendance(session, record)

    # Load all session sources first: a later session can document a correction.
    for gov_id, review in reviews.items():
        session = Session.objects.get(mandate=mandate, gov_id=gov_id)
        stats["aggregate_votes"] += add_minutes_review(session, review)

    current = Session.objects.filter(
        gov_id=CURRENT_SESSION_ID,
        mandate__description="Občina Komen 2026–2030",
        organizations=council,
    ).first()
    if current:
        stats["links"] += add_sources(current, CURRENT_SOURCES)
    return stats


def main():
    path = Path(__file__).with_name("komen_sessions_2022_2026.json")
    reviews_path = path.with_name("komen_minutes_2022_2026.json")
    entries = json.loads(path.read_text(encoding="utf-8"))
    reviews = json.loads(reviews_path.read_text(encoding="utf-8"))
    attendance_path = path.with_name("komen_attendance_2022_2026.json")
    attendance = json.loads(attendance_path.read_text(encoding="utf-8"))
    print(json.dumps(import_sessions(entries, reviews, attendance)))
