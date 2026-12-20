"""Import archived council announcements, agendas and source links for Komen.

The snapshots contain proposed agendas and decisions verified against minutes.
Run from Parladata:
    python manage.py shell -c 'from scripts.import_komen_sessions import main; main()'
"""

import json
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.db import transaction

from parladata.models import AgendaItem, Ballot, Link, Motion, Organization, Session, Vote
from parladata.models.common import Mandate
from parladata.models.memberships import PersonMembership
from parladata.models.question import Answer, Question
from parlacards.attendance import classify_attendance

ZONE = ZoneInfo("Europe/Ljubljana")
SOURCE_TAG = "komen-session-source"
MATERIAL_TAG = "komen-session-material"
PUBLISHED_ACT_TAG = "komen-published-act"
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


def add_sources(session, sources, tag=SOURCE_TAG):
    created = 0
    for source in sources:
        url = urlsplit(source["url"])
        source_note = source["note"]
        if tag == SOURCE_TAG and (
            "objavljen za potrditev" in source_note.lower()
            or "objavljen za potrditev" in source["name"].lower()
            or "osnutek zapisnika" in source_note.lower()
            or "osnutek zapisnika" in source["name"].lower()
        ):
            source_note = "Objavljeni osnutek; potrditev ni dokazana"
        is_gazette = (
            tag == PUBLISHED_ACT_TAG
            and url.netloc == "pisrs.si"
            and url.path.startswith("/api/uradni-list/objava/")
            and url.path.endswith(".pdf")
        )
        if url.scheme != "https" or not (url.netloc == "www.komen.si" or is_gazette):
            raise ValueError(f"Not an official Komen source: {source['url']}")
        link, was_created = Link.objects.get_or_create(
            session=session,
            url=source["url"],
            defaults={"name": source["name"], "note": source_note},
        )
        changed = []
        if tag == SOURCE_TAG:
            for field, value in (("name", source["name"]), ("note", source_note)):
                if getattr(link, field) != value:
                    setattr(link, field, value)
                    changed.append(field)
        if changed:
            link.save(update_fields=[*changed, "updated_at"])
        if not link.tags.filter(name=tag).exists():
            link.tags.add(tag)
            link.save(update_fields=["updated_at"])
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


def minutes_status(entry):
    status = entry.get("minutes_status")
    if status is None:
        draft = any(
            "osnutek zapisnika" in (
                source.get("name", "") + " " + source.get("note", "")
            ).lower()
            for source in entry.get("sources", [])
        )
        status = "draft" if draft else (
            "confirmed" if entry["has_minutes_link"] else "missing"
        )
    if status not in {"confirmed", "draft", "missing"}:
        raise ValueError(f"Invalid minutes_status for {entry['gov_id']}: {status}")
    return status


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
    source_session = Session.objects.filter(
        gov_id=source_session_id, mandate=session.mandate
    ).first()
    if not source_session or not source_session.links.filter(url=source).exists():
        raise ValueError(f"Missing official minutes for {session.gov_id}")
    session_is_draft = session.links.filter(
        note__icontains="osnutek zapisnika"
    ).exists() or session.links.filter(name__icontains="osnutek zapisnika").exists()

    agenda_items = {item.order: item for item in session.agenda_items.all()}
    summaries = defaultdict(list)
    for order, text in review.get("agenda_notes", {}).items():
        summaries[int(order)].append(text)
    numbers = set()
    votes_added = 0
    managed_prefix = f"komen-{session.gov_id}-decision-"
    current_ids = {
        f"komen-{session.gov_id}-decision-{decision['number']}"
        for decision in review["decisions"]
    }
    old_motions = Motion.objects.filter(
        session=session, gov_id__startswith=managed_prefix
    ).exclude(gov_id__in=current_ids)
    touched_orders = set(
        order
        for order in Motion.objects.filter(
            session=session, gov_id__startswith=managed_prefix
        ).values_list("agenda_items__order", flat=True)
        if order is not None
    )
    old_motions.delete()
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
        # Minutes can first appear as a draft and later be corrected.  Keep
        # the imported decision canonical on every run, rather than leaving
        # the values from the first import in place.
        motion_fields = {
            "title": title,
            "summary": decision["summary"],
            "text": decision["summary"],
            "result": decision["passed"],
            "datetime": session.start_time,
        }
        motion_changed = [
            field for field, value in motion_fields.items()
            if getattr(motion, field) != value
        ]
        if motion_changed:
            for field, value in motion_fields.items():
                setattr(motion, field, value)
            motion.save(update_fields=[*motion_changed, "updated_at"])
        if not decision.get("added_to_agenda"):
            motion.agenda_items.clear()
            motion.agenda_items.add(item)
        else:
            motion.agenda_items.clear()
        review_link, _ = Link.objects.get_or_create(
            motion=motion,
            url=source,
            defaults={
                "name": (
                    "Objavljeni osnutek zapisnika"
                    if session_is_draft
                    else "Uradni zapisnik seje"
                )
            },
        )
        review_link_name = (
            "Objavljeni osnutek zapisnika"
            if session_is_draft
            else "Uradni zapisnik seje"
        )
        if review_link.name != review_link_name:
            review_link.name = review_link_name
            review_link.save(update_fields=["name", "updated_at"])
        if extra_source := decision.get("source"):
            if not session.links.filter(url=extra_source).exists():
                raise ValueError(f"Missing linked source for decision {number}")
            Link.objects.get_or_create(
                motion=motion, url=extra_source, defaults={"name": "Dodatni vir za sklep"}
            )
        canonical_urls = [source] + ([extra_source] if extra_source else [])
        motion.links.exclude(url__in=canonical_urls).delete()
        if decision.get("partial_tally"):
            # Vote cards would display unreported options as zero. Keep the
            # reported figures in the minutes summary only.
            Vote.objects.filter(motion=motion).delete()
            continue
        if decision.get("shared_vote"):
            Vote.objects.filter(motion=motion).delete()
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
        vote_changed = []
        vote_values = {
            "name": decision.get("vote_title", title),
            "result": decision["passed"],
            "timestamp": (
                session.end_time if session.classification == "correspondent"
                else session.start_time
            ),
        }
        for field, value in vote_values.items():
            if getattr(vote, field) != value:
                setattr(vote, field, value)
                vote_changed.append(field)
        if vote_changed:
            vote.save(update_fields=[*vote_changed, "updated_at"])
        expected = {
            option: count for option, count in tally.items()
        }
        actual = {
            option: count
            for option in ("for", "against", "abstain")
            for count in [Ballot.objects.filter(vote=vote, option=option).count()]
            if count
        }
        if actual != expected:
            Ballot.objects.filter(vote=vote).delete()
            Ballot.objects.bulk_create(
                [
                    Ballot(vote=vote, option=option)
                    for option, count in tally.items()
                    for _ in range(count)
                ]
            )
        if created:
            votes_added += 1

    for order in (touched_orders | set(summaries)):
        if order is None:
            continue
        item = agenda_items[order]
        new_text = "\n\n".join(summaries.get(order, [])) or None
        if item.text != new_text:
            item.text = new_text
            item.save(update_fields=["text", "updated_at"])
    return votes_added


def remove_minutes_review(session):
    managed = Motion.objects.filter(
        session=session, gov_id__startswith=f"komen-{session.gov_id}-decision-"
    )
    touched_orders = set(managed.values_list("agenda_items__order", flat=True))
    managed.delete()
    for order in touched_orders - {None}:
        item = session.agenda_items.filter(order=order).first()
        if item and item.text:
            item.text = None
            item.save(update_fields=["text", "updated_at"])


def validate_partial_reasons(record, gov_id):
    partial_names = set(record.get("late", [])) | set(record.get("left_early", []))
    partial_reasons = record.get("partial_reasons", {})
    if not isinstance(partial_reasons, dict):
        raise ValueError(f"Invalid partial reasons for {gov_id}")
    if set(partial_reasons) - partial_names:
        raise ValueError(f"Partial reason has no partial status for {gov_id}")
    if any(not isinstance(reason, str) or not reason.strip() for reason in partial_reasons.values()):
        raise ValueError(f"Empty partial reason for {gov_id}")
    if partial_names - set(partial_reasons):
        raise ValueError(f"Missing partial reason for {gov_id}")


def add_minutes_attendance(session, record):
    if not session.links.filter(url=record["source"]).exists():
        raise ValueError(f"Missing official attendance source for {session.gov_id}")
    names = record.get("opening_present", [])
    absent = record.get("absent", [])
    validate_partial_reasons(record, session.gov_id)
    classify_attendance(record, names + absent + record.get("late", []) + record.get("left_early", []))
    if names and len(names) != record.get("opening_count"):
        raise ValueError(f"Inconsistent attendance for {session.gov_id}")
    if session.minutes_attendance != record:
        session.minutes_attendance = record
        session.save(update_fields=["minutes_attendance", "updated_at"])
        return True
    return False


def reconcile_minutes_attendance(session, record):
    if record is not None:
        return add_minutes_attendance(session, record)
    if session.minutes_attendance is None:
        return False
    session.minutes_attendance = None
    session.save(update_fields=["minutes_attendance", "updated_at"])
    return True


def reconcile_agenda_items(session, titles):
    created = 0
    agenda_orders = set(range(1, len(titles) + 1))
    for order, title in enumerate(titles, start=1):
        item, was_created = AgendaItem.objects.get_or_create(
            session=session, order=order, defaults={"name": title}
        )
        created += was_created
        if item.name != title:
            item.name = title
            item.save(update_fields=["name", "updated_at"])

    stale_items = session.agenda_items.exclude(order__in=agenda_orders)
    Motion.objects.filter(
        session=session,
        gov_id__startswith=f"komen-{session.gov_id}-decision-",
        agenda_items__in=stale_items,
    ).distinct().delete()
    stale_items.delete()
    return created


def validate_question_source(value):
    url = urlsplit(value)
    if url.scheme != "https" or url.netloc != "www.komen.si" or not url.path.startswith(
        ("/mma/", "/novice/seje-obcinskega-sveta/")
    ):
        raise ValueError(f"Not an official Komen question source: {value}")


def import_questions(session, council, records):
    created = 0
    keys = set()
    for record in records:
        key = record["key"]
        kind = record["type"]
        if not key or key in keys or kind not in {"question", "initiative"}:
            raise ValueError(f"Invalid question {key} for {session.gov_id}")
        keys.add(key)
        validate_question_source(record["source"])
        names = record["authors"]
        if not names or len(set(names)) != len(names):
            raise ValueError(f"Missing or duplicate author for {key}")
        authors = []
        for name in names:
            membership = PersonMembership.valid_at(session.start_time).get(
                organization=council,
                mandate=session.mandate,
                role="voter",
                member__personname__value=name,
                member__personname__valid_to__isnull=True,
            )
            authors.append(membership.member_id)

        answer = record.get("answer")
        answer_timestamp = None
        if answer:
            validate_question_source(answer["source"])
            if date.fromisoformat(answer["date"]) < session.start_time.date():
                raise ValueError(f"Answer precedes question {key}")
            answer_timestamp = local_time(answer["date"])
        question, was_created = Question.objects.get_or_create(
            session=session,
            mandate=session.mandate,
            gov_id=f"komen-{session.gov_id}-{key}",
            defaults={
                "timestamp": session.start_time,
                "title": record["title"],
                "type_of_question": kind,
                "answer_timestamp": answer_timestamp,
            },
        )
        question_fields = {
            "timestamp": session.start_time,
            "title": record["title"],
            "type_of_question": kind,
            "answer_timestamp": answer_timestamp,
        }
        changed = []
        for field, value in question_fields.items():
            if getattr(question, field) != value:
                setattr(question, field, value)
                changed.append(field)
        if changed:
            question.save(update_fields=[*changed, "updated_at"])
        question.person_authors.set(authors)
        Link.objects.filter(question=question).exclude(url=record["source"]).delete()
        Link.objects.update_or_create(
            question=question,
            url=record["source"],
            defaults={"name": "Uradni vir za vprašanje ali pobudo"},
        )
        question.answers.all().delete()
        if answer:
            stored_answer = Answer.objects.create(
                question=question,
                timestamp=answer_timestamp,
                text=answer["text"],
            )
            Link.objects.create(
                answer=stored_answer,
                url=answer["source"],
                name="Uradni vir za odgovor",
            )
        created += was_created
    Question.objects.filter(
        session=session, gov_id__startswith=f"komen-{session.gov_id}-"
    ).exclude(
        gov_id__in={f"komen-{session.gov_id}-{key}" for key in keys}
    ).delete()
    return created


@transaction.atomic
def import_sessions(entries, reviews=None, attendance=None, materials=None, questions=None):
    reviews = reviews or {}
    attendance = attendance or {}
    materials = materials or {}
    questions = questions or {}
    known_ids = {entry["gov_id"] for entry in entries}
    if (reviews.keys() | attendance.keys() | materials.keys() | questions.keys()) - known_ids:
        raise ValueError("Extra data for a session outside the snapshot")
    council = Organization.objects.get(
        latest_name="Občinski svet Občine Komen", classification="house"
    )
    mandate = Mandate.objects.get(description="Občina Komen 2022–2026")
    beginning = as_local_time(mandate.beginning)
    ending = as_local_time(mandate.ending)
    stats = dict(sessions=0, agenda_items=0, links=0, aggregate_votes=0, attendance=0)
    stats.update(materials=0, questions=0)
    for entry in entries:
        status = minutes_status(entry)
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
                    "in_review": status != "confirmed",
            },
        )
        stats["sessions"] += created
        canonical = {
            "name": entry["name"],
            "classification": entry["kind"],
            "start_time": start,
            "end_time": end,
            "in_review": status != "confirmed",
        }
        changed = []
        for field, value in canonical.items():
            if getattr(session, field) != value:
                setattr(session, field, value)
                changed.append(field)
        if changed:
            session.save(update_fields=[*changed, "updated_at"])
        session.organizations.add(council)
        stats["agenda_items"] += reconcile_agenda_items(session, entry["agenda"])
        stats["links"] += add_sources(session, entry["sources"])
        stats["links"] += add_sources(
            session, entry.get("published_acts", []), tag=PUBLISHED_ACT_TAG
        )
        stats["materials"] += add_sources(
            session, materials.get(entry["gov_id"], []), tag=MATERIAL_TAG
        )
        stats["questions"] += import_questions(
            session, council, questions.get(entry["gov_id"], [])
        )
        if recorded_vote := entry.get("recorded_vote"):
            stats["aggregate_votes"] += add_recorded_vote(
                session, recorded_vote, end
            )

        stats["attendance"] += reconcile_minutes_attendance(
            session, attendance.get(entry["gov_id"])
        )

    # Load all session sources first: a later session can document a correction.
    for session in Session.objects.filter(mandate=mandate, gov_id__in=known_ids):
        if session.gov_id not in reviews:
            remove_minutes_review(session)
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
    materials_path = path.with_name("komen_materials_2022_2026.json")
    materials = json.loads(materials_path.read_text(encoding="utf-8"))
    questions_path = path.with_name("komen_questions_2022_2026.json")
    questions = json.loads(questions_path.read_text(encoding="utf-8"))
    print(json.dumps(import_sessions(entries, reviews, attendance, materials, questions)))
