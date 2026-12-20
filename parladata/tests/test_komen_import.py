import json
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase
from django.utils.timezone import get_current_timezone

from parladata.models import AgendaItem, Ballot, Link, Mandate, Motion, Session, Vote
from parladata.models.question import Answer, Question
from scripts.import_komen_sessions import (
    add_minutes_attendance,
    add_minutes_review,
    import_questions,
    minutes_status,
    reconcile_agenda_items,
    reconcile_minutes_attendance,
    remove_minutes_review,
    validate_partial_reasons,
)
from parlacards.attendance import classify_attendance
from parladata.models import Organization, OrganizationMembership, Person, PersonMembership
from parladata.models.versionable_properties import OrganizationName
from scripts.import_komen_councils import import_working_bodies, main


class KomenImportTest(TestCase):
    def setUp(self):
        self.mandate = Mandate.objects.create(
            description="Občina Komen 2022–2026",
            beginning=datetime(2022, 1, 1, tzinfo=get_current_timezone()),
            ending=datetime(2027, 1, 1, tzinfo=get_current_timezone()),
        )
        self.session = Session.objects.create(
            mandate=self.mandate,
            gov_id="2026072013543859",
            name="24. redna seja",
            start_time=datetime(2026, 7, 29, 17, tzinfo=get_current_timezone()),
        )
        self.item = AgendaItem.objects.create(
            session=self.session, order=1, name="Točka"
        )
        self.source = "https://www.komen.si/mma/zapisnik.pdf/1/"
        Link.objects.create(
            session=self.session, url=self.source, name="Osnutek zapisnika"
        )

    def review(self, **decision):
        base = {
            "number": 1,
            "agenda_order": 1,
            "minutes_order": 1,
            "title": "Sklep",
            "summary": "Povzetek",
            "passed": True,
            "tally": {"for": 1, "against": 0},
        }
        base.update(decision)
        return {"source": self.source, "decisions": [base]}

    def test_questions_snapshot_removes_answer_and_question(self):
        question = Question.objects.create(
            session=self.session,
            mandate=self.mandate,
            gov_id="komen-2026072013543859-old",
            title="Stara vsebina",
        )
        answer = Answer.objects.create(question=question, text="Stari odgovor")
        Link.objects.create(answer=answer, url=self.source)

        import_questions(self.session, None, [])

        self.assertFalse(Question.objects.filter(pk=question.pk).exists())
        self.assertFalse(Answer.objects.filter(pk=answer.pk).exists())
        self.assertFalse(Link.objects.filter(answer_id=answer.pk).exists())

    def test_partial_tally_and_removed_decision_remove_vote_and_ballots(self):
        add_minutes_review(self.session, self.review())
        motion = Motion.objects.get(session=self.session)
        self.assertEqual(
            motion.links.get(url=self.source).name,
            "Objavljeni osnutek zapisnika",
        )
        vote = Vote.objects.get(motion=motion)
        Ballot.objects.create(vote=vote, option="for")

        add_minutes_review(self.session, self.review(partial_tally=True))
        self.assertFalse(Vote.objects.filter(motion=motion).exists())
        self.assertFalse(Ballot.objects.filter(vote=vote).exists())

        add_minutes_review(self.session, {"source": self.source, "decisions": []})
        self.assertFalse(Motion.objects.filter(pk=motion.pk).exists())

    def test_removed_review_clears_managed_data_only(self):
        add_minutes_review(self.session, self.review())
        managed = Motion.objects.get(session=self.session)
        manual = Motion.objects.create(
            session=self.session, gov_id="manual-motion", title="Ročni sklep"
        )
        self.item.text = "Povzetek sklepa"
        self.item.save()
        remove_minutes_review(self.session)
        remove_minutes_review(self.session)
        self.assertFalse(Motion.objects.filter(pk=managed.pk).exists())
        self.assertTrue(Motion.objects.filter(pk=manual.pk).exists())
        self.item.refresh_from_db()
        self.assertIsNone(self.item.text)

    def test_missing_attendance_clears_previous_record(self):
        self.session.minutes_attendance = {"opening_present": ["A"]}
        self.session.save()
        self.assertTrue(reconcile_minutes_attendance(self.session, None))
        self.session.refresh_from_db()
        self.assertIsNone(self.session.minutes_attendance)
        self.assertFalse(reconcile_minutes_attendance(self.session, None))

    def test_agenda_items_are_reconciled_canonically_and_idempotently(self):
        extra = AgendaItem.objects.create(
            session=self.session, order=2, name="Odvečna točka"
        )
        motion = Motion.objects.create(
            session=self.session,
            gov_id=f"komen-{self.session.gov_id}-decision-2",
            title="Sklep",
        )
        motion.agenda_items.add(extra)

        self.assertEqual(reconcile_agenda_items(self.session, ["Nov naslov"]), 0)
        self.item.refresh_from_db()
        self.assertEqual(self.item.name, "Nov naslov")
        self.assertFalse(AgendaItem.objects.filter(pk=extra.pk).exists())
        self.assertFalse(Motion.objects.filter(pk=motion.pk).exists())
        self.assertEqual(reconcile_agenda_items(self.session, ["Nov naslov"]), 0)

    def test_explicit_minutes_status_for_draft_and_missing(self):
        entries = json.loads(
            Path(__file__).parents[1]
            .joinpath("scripts/komen_sessions_2022_2026.json")
            .read_text(encoding="utf-8")
        )
        by_name = {entry["name"]: entry for entry in entries}
        self.assertEqual(minutes_status(by_name["24. redna seja"]), "draft")
        self.assertEqual(minutes_status(by_name["25. redna seja"]), "missing")

    def test_partial_attendance_has_verified_reason(self):
        records = json.loads(
            Path(__file__).parents[1]
            .joinpath("scripts/komen_attendance_2022_2026.json")
            .read_text(encoding="utf-8")
        )
        record = records["2026072013543859"]
        validate_partial_reasons(record, "2026072013543859")
        self.assertEqual(
            records["2026072013543859"]["partial_reasons"]["Metka Zver"],
            "Seji se je pridružila ob 17.04.",
        )
        self.assertEqual(
            records["2026072013543859"]["partial_reasons"]["Ivo Kobal"],
            "Seji se je pridružil ob 17.07.",
        )

    def test_corrected_komen_attendance_records(self):
        records = json.loads(
            Path(__file__).parents[1]
            .joinpath("scripts/komen_attendance_2022_2026.json")
            .read_text(encoding="utf-8")
        )
        roster = [
            "Alenka Tavčar", "Marko Bandelli", "Damjan Grmek",
            "Adrijana Konjedič", "Urban Grmek Masič", "Stojan Kosmina",
            "Dunja Peric", "Jožef Strnad", "Goran Živec", "Metka Zver",
            "Ivo Kobal", "David Zega", "Bojan Žlebnik",
        ]
        expected = {
            "2023051114250550": (9, 1, 3, {"Stojan Kosmina": "partial"}),
            "2024031809184002": (12, 0, 1, {"Ivo Kobal": "absent"}),
            "2023092213022608": (10, 1, 2, {"Alenka Tavčar": "partial"}),
            "2023121113132006": (11, 1, 1, {"Alenka Tavčar": "absent", "Urban Grmek Masič": "partial"}),
            "2024041815183256": (12, 1, 0, {"Marko Bandelli": "partial"}),
            "2024060213424082": (11, 1, 1, {"Dunja Peric": "absent", "Ivo Kobal": "partial"}),
            "2025040310493062": (12, 0, 1, {"Goran Živec": "present", "Dunja Peric": "absent"}),
            "2025051912011347": (11, 1, 1, {"Marko Bandelli": "partial", "Dunja Peric": "present", "Ivo Kobal": "absent"}),
            "2025120815142737": (10, 0, 3, {"Dunja Peric": "present", "Damjan Grmek": "absent", "Metka Zver": "absent", "Adrijana Konjedič": "absent"}),
            "2026021613162437": (11, 1, 1, {"Bojan Žlebnik": "present", "Goran Živec": "absent", "Ivo Kobal": "partial"}),
        }
        reasons = {
            "2023051114250550": ("Stojan Kosmina", "V zapisniku je navedeno: »Kosmina Stojan ob 8.45 uri zapusti sejo.«"),
            "2023092213022608": ("Alenka Tavčar", "Ob 19.00 je zapustila sejo."),
            "2023121113132006": ("Urban Grmek Masič", "Tik pred obravnavo 2. točke se je pridružil seji."),
            "2024041815183256": ("Marko Bandelli", "Ob 18.10 se je pri 3. točki pridružil seji."),
            "2024060213424082": ("Ivo Kobal", "Ob 17.07 se je pridružil seji."),
            "2025051912011347": ("Marko Bandelli", "Ob 17.12 se je pridružil seji."),
            "2026021613162437": ("Ivo Kobal", "Ob 18.50 je odšel iz sejne sobe."),
        }
        for gov_id, (present, partial, absent, key_statuses) in expected.items():
            with self.subTest(gov_id=gov_id):
                record = records[gov_id]
                validate_partial_reasons(record, gov_id)
                statuses, _ = classify_attendance(record, roster)
                self.assertEqual(list(statuses.values()).count("present"), present)
                self.assertEqual(list(statuses.values()).count("partial"), partial)
                self.assertEqual(list(statuses.values()).count("absent"), absent)
                self.assertEqual(list(statuses.values()).count("unknown"), 0)
                for name, status in key_statuses.items():
                    self.assertEqual(statuses[name], status)
                if gov_id == "2024031809184002":
                    self.assertEqual(record["opening_count"], 12)
                    self.assertEqual(record["absent"], ["Ivo Kobal"])
                if gov_id == "2023051114250550":
                    self.assertEqual(record["left_early"], ["Stojan Kosmina"])
                if gov_id in reasons:
                    name, reason = reasons[gov_id]
                    self.assertEqual(record["partial_reasons"][name], reason)

    def test_official_attendance_additions(self):
        records = json.loads(
            Path(__file__).parents[1]
            .joinpath("scripts/komen_attendance_2022_2026.json")
            .read_text(encoding="utf-8")
        )
        roster = [
            "Alenka Tavčar", "Marko Bandelli", "Damjan Grmek",
            "Adrijana Konjedič", "Urban Grmek Masič", "Stojan Kosmina",
            "Dunja Peric", "Jožef Strnad", "Goran Živec", "Metka Zver",
            "Ivo Kobal", "David Zega", "Bojan Žlebnik",
        ]
        statuses, _ = classify_attendance(records["2024111811230631"], roster)
        self.assertEqual(list(statuses.values()).count("present"), 12)
        self.assertEqual(statuses["Ivo Kobal"], "absent")
        self.assertEqual(list(statuses.values()).count("unknown"), 0)

        changes_by_session = {
            gov_id: " ".join(records[gov_id].get("changes", []))
            for gov_id in (
                "2026021613162437",
                "2026032013320960",
                "2026051112190650",
            )
        }
        self.assertIn("Ivo Kobal", changes_by_session["2026021613162437"])
        self.assertIn("vrnil", changes_by_session["2026021613162437"])
        self.assertIn("razpravi", changes_by_session["2026021613162437"])
        for name, time in (
            ("Stojan Kosmina", "19.01"),
            ("Ivo Kobal", "19.05"),
        ):
            self.assertIn(name, changes_by_session["2026032013320960"])
            self.assertIn(time, changes_by_session["2026032013320960"])
        self.assertIn("ponovno zasedla mesti", changes_by_session["2026032013320960"])
        for fact in ("Dunja Peric", "11 svetnikov", "Stojan Kosmina", "19.05", "19.10"):
            self.assertIn(fact, changes_by_session["2026051112190650"])

        for gov_id in ("2026032013320960", "2026051112190650"):
            record = records[gov_id]
            self.assertEqual(record.get("left_early", []), [])
            self.assertEqual(record.get("late", []), [])
            statuses, _ = classify_attendance(record, roster)
            self.assertEqual(statuses["Stojan Kosmina"], "present")
            if gov_id == "2026032013320960":
                self.assertEqual(statuses["Ivo Kobal"], "present")
            else:
                self.assertEqual(statuses["Dunja Peric"], "present")

    def test_audit_changes_allow_temporary_departure_without_partial_status(self):
        for gov_id in ("2025051912011347", "2025120815142737"):
            record = json.loads(
                Path(__file__).parents[1]
                .joinpath("scripts/komen_attendance_2022_2026.json")
                .read_text(encoding="utf-8")
            )[gov_id]
            validate_partial_reasons(record, gov_id)
            self.assertNotIn("Dunja Peric", record.get("left_early", []))
            self.assertNotIn("Dunja Peric", record.get("partial_reasons", {}))
            self.assertTrue(any("Dunja Peric" in change for change in record["changes"]))

    def test_session_34_attendance_import_resolves_printed_contradiction(self):
        records = json.loads(
            Path(__file__).parents[1]
            .joinpath("scripts/komen_attendance_2022_2026.json")
            .read_text(encoding="utf-8")
        )
        record = records["2026061109220836"]
        session = Session.objects.create(
            mandate=self.mandate,
            gov_id="2026061109220836",
            name="23. redna seja",
            start_time=datetime(2026, 6, 22, 17, tzinfo=get_current_timezone()),
        )
        Link.objects.create(session=session, url=record["source"], name="Zapisnik")
        add_minutes_attendance(session, record)

        roster = [
            "Alenka Tavčar", "Marko Bandelli", "Damjan Grmek",
            "Adrijana Konjedič", "Urban Grmek Masič", "Stojan Kosmina",
            "Jožef Strnad", "Goran Živec", "David Zega", "Dunja Peric",
            "Bojan Žlebnik", "Metka Zver", "Ivo Kobal",
        ]
        statuses, unknown = classify_attendance(session.minutes_attendance, roster)
        self.assertEqual(statuses["Ivo Kobal"], "absent")
        self.assertEqual(statuses["Stojan Kosmina"], "partial")
        self.assertEqual(
            session.minutes_attendance["partial_reasons"]["Stojan Kosmina"],
            "Ob 21.00 je med 18. točko sejo zapustil Stojan Kosmina.",
        )
        self.assertEqual(list(statuses.values()).count("absent"), 1)
        self.assertEqual(list(statuses.values()).count("partial"), 1)
        self.assertEqual(list(statuses.values()).count("present"), 11)
        self.assertEqual(list(statuses.values()).count("unknown"), 0)
        self.assertEqual(unknown, set(roster))

    def test_partial_reasons_must_cover_each_explicit_change(self):
        with self.assertRaises(ValueError):
            validate_partial_reasons(
                {
                    "late": ["Nekdanji svetnik"],
                    "left_early": [],
                    "partial_reasons": {},
                },
                "test-session",
            )
        with self.assertRaises(ValueError):
            validate_partial_reasons(
                {
                    "late": ["Nekdanji svetnik"],
                    "left_early": [],
                    "partial_reasons": {
                        "Nekdanji svetnik": "Seji se je pridružil.",
                        "Druga oseba": "Ni bila prisotna.",
                    },
                },
                "test-session",
            )


class KomenWorkingBodiesImportTest(TestCase):
    @patch("scripts.import_komen_councils.import_working_bodies")
    @patch("scripts.import_komen_councils.import_councils", return_value=["term"])
    def test_main_imports_mandates_before_working_bodies(self, councils, bodies):
        order = []
        councils.side_effect = lambda terms: order.append("councils") or ["term"]
        bodies.side_effect = lambda records: order.append("bodies")
        main()
        self.assertEqual(order, ["councils", "bodies"])
        self.assertEqual(councils.call_count, 1)
        self.assertEqual(bodies.call_count, 1)

    def setUp(self):
        self.mandate = Mandate.objects.create(
            description="Občina Komen 2022–2026",
            beginning=datetime(2022, 12, 14, tzinfo=get_current_timezone()),
            ending=datetime(2026, 12, 17, tzinfo=get_current_timezone()),
        )
        root = Organization.objects.create(classification="root")
        OrganizationName.objects.create(owner=root, value="Občina Komen")
        self.council = Organization.objects.create(classification="house", parent=root)
        OrganizationName.objects.create(owner=self.council, value="Občinski svet Občine Komen")

    def test_import_roles_replacement_and_idempotency(self):
        records = json.loads(Path(__file__).parents[1].joinpath(
            "scripts/komen_working_bodies_2022_2026.json"
        ).read_text(encoding="utf-8"))
        import_working_bodies(records)
        self.assertEqual(Organization.objects.filter(parent=self.council).count(), 6)
        self.assertEqual(PersonMembership.objects.filter(organization__parent=self.council, role="president").count(), 6)
        body = Organization.objects.get(
            latest_name="Odbor za gospodarstvo, okolje in prostor ter gospodarske javne službe"
        )
        dalibor = PersonMembership.objects.get(
            organization=body, member_id=Person.objects.get(latest_name="Dalibor Kosmina").pk
        )
        self.assertEqual(dalibor.end_time.date().isoformat(), "2024-09-10")
        andrej = PersonMembership.objects.get(
            member_id=Person.objects.get(latest_name="Andrej Malgaj").pk
        )
        self.assertEqual(andrej.start_time.date().isoformat(), "2024-09-11")
        without_replacement = json.loads(json.dumps(records))
        next(
            item
            for item in without_replacement
            if item["name"] == body.latest_name
        ).pop("replacements")
        import_working_bodies(without_replacement)
        self.assertFalse(
            PersonMembership.objects.filter(member_id=andrej.member_id).exists()
        )
        dalibor.refresh_from_db()
        self.assertEqual(dalibor.end_time.date(), self.mandate.ending.date())
        with self.assertRaises(ValueError):
            invalid = json.loads(json.dumps(records))
            invalid[2]["replacements"][0]["outgoing"] = "Not a member"
            import_working_bodies(invalid)
        import_working_bodies(records)
        before = (Organization.objects.count(), OrganizationMembership.objects.count(), PersonMembership.objects.count())
        import_working_bodies(records)
        self.assertEqual(before, (Organization.objects.count(), OrganizationMembership.objects.count(), PersonMembership.objects.count()))
