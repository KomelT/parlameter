"""Import verified opening council rosters, not sessions or voting records.

Run from the Parladata directory with:
    python manage.py shell -c 'from scripts.import_komen_councils import main; main()'
Requires an existing Komen council and umbrella organization.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.db import transaction

from parladata.models import Link, Organization
from parladata.models.common import Mandate
from parladata.models.memberships import OrganizationMembership, PersonMembership
from parladata.models.versionable_properties import (
    OrganizationEmail,
    OrganizationName,
    PersonName,
)

ZONE = ZoneInfo("Europe/Ljubljana")


def local_midnight(date):
    return datetime.fromisoformat(date).replace(tzinfo=ZONE)


def membership_periods(name, start, end, replacement):
    if not replacement:
        return [(name, start, end)]
    last_day = local_midnight(replacement["last_day"])
    incoming_start = local_midnight(replacement["confirmed"])
    if not start <= last_day < incoming_start <= end:
        raise ValueError(f"Invalid replacement dates for {name}")
    outgoing_end = last_day + timedelta(days=1, microseconds=-1)
    return [
        (name, start, outgoing_end),
        (replacement["incoming"], incoming_start, end),
    ]


def named_record(name_model, name, **defaults):
    record = name_model.objects.filter(value=name, valid_to__isnull=True)
    record = record.filter(
        **{f"owner__{key}": value for key, value in defaults.items()}
    )
    if record.exists():
        return record.get().owner
    owner_model = name_model._meta.get_field("owner").remote_field.model
    owner = owner_model.objects.create(**defaults)
    name_model.objects.create(value=name, owner=owner)
    return owner


def seed_municipality_information(municipality):
    if not OrganizationEmail.objects.filter(
        owner=municipality, valid_to__isnull=True
    ).exists():
        OrganizationEmail.objects.create(owner=municipality, value="obcina@komen.si")

    for tag, name, url in (
        ("website", "Uradno spletno mesto Občine Komen", "https://www.komen.si/"),
        ("budget", "Proračun Občine Komen", "https://www.komen.si/obcina/proracun/"),
    ):
        if Link.objects.filter(organization=municipality, tags__name=tag).exists():
            continue
        link, _ = Link.objects.get_or_create(
            organization=municipality, url=url, defaults={"name": name}
        )
        link.tags.add(tag)


def import_mayors(municipality, mandate, term):
    mayor = term.get("mayor")
    if not mayor:
        return

    start = local_midnight(term["beginning"])
    end = local_midnight(term["end_before"]) - timedelta(microseconds=1)
    periods = [(mayor, start, end)]
    if acting_mayor := term.get("acting_mayor"):
        handover = local_midnight(acting_mayor["from"])
        if not start < handover <= end:
            raise ValueError(f"Invalid mayor handover for {term['name']}")
        periods = [
            (mayor, start, handover - timedelta(microseconds=1)),
            (acting_mayor["name"], handover, end),
        ]

    for name, start_time, end_time in periods:
        PersonMembership.objects.get_or_create(
            organization=municipality,
            mandate=mandate,
            member=named_record(PersonName, name),
            role="leader",
            defaults={"start_time": start_time, "end_time": end_time},
        )


@transaction.atomic
def import_councils(terms):
    council = Organization.objects.get(
        latest_name="Občinski svet Občine Komen", classification="house"
    )
    municipality = council.parent
    if not municipality or municipality.classification != "root":
        raise ValueError("Občinski svet Občine Komen needs a root parent")

    seed_municipality_information(municipality)

    dropdown = []
    for term in terms:
        start = local_midnight(term["beginning"])
        end = local_midnight(term["end_before"])
        end -= timedelta(microseconds=1)
        groups = term.get("groups", {})
        unclassified = term.get("members", [])
        names = unclassified + [name for members in groups.values() for name in members]
        if len(names) != 13 or len(set(names)) != 13 or end <= start:
            raise ValueError(f"Invalid verified roster for {term['name']}")

        replacements = {r["outgoing"]: r for r in term.get("replacements", [])}
        if set(replacements) - set(names):
            raise ValueError(f"Unknown outgoing member for {term['name']}")

        mandate, _ = Mandate.objects.get_or_create(
            description=f"Občina Komen {term['name']}",
            defaults={"beginning": start, "ending": end},
        )
        dates = {"start_time": start, "end_time": end}
        import_mayors(municipality, mandate, term)
        OrganizationMembership.objects.get_or_create(
            organization=municipality, member=council, mandate=mandate, defaults=dates
        )
        for group_name, members in groups.items():
            group = named_record(
                OrganizationName, group_name, classification="pg", parent=council
            )
            OrganizationMembership.objects.get_or_create(
                organization=council, member=group, mandate=mandate, defaults=dates
            )
            for name in members:
                for member_name, member_start, member_end in membership_periods(
                    name, start, end, replacements.get(name)
                ):
                    person = named_record(PersonName, member_name)
                    member_dates = {
                        "start_time": member_start,
                        "end_time": member_end,
                    }
                    PersonMembership.objects.get_or_create(
                        member=person,
                        organization=group,
                        mandate=mandate,
                        role="member",
                        defaults=member_dates,
                    )
                    council_membership, _ = PersonMembership.objects.get_or_create(
                        member=person,
                        organization=council,
                        mandate=mandate,
                        role="voter",
                        defaults={**member_dates, "on_behalf_of": group},
                    )
                    # Earlier imports may know the person but not their list.
                    if council_membership.on_behalf_of_id is None:
                        council_membership.on_behalf_of = group
                        council_membership.save(update_fields=["on_behalf_of"])
                    elif council_membership.on_behalf_of_id != group.id:
                        raise ValueError(
                            f"Conflicting list for {member_name}, {term['name']}"
                        )
        for name in unclassified:
            person = named_record(PersonName, name)
            PersonMembership.objects.get_or_create(
                member=person,
                organization=council,
                mandate=mandate,
                role="voter",
                defaults=dates,
            )
        matches = council.query_voters(start).values_list("latest_name", flat=True)
        if sorted(matches) != sorted(names):
            raise ValueError(f"Unexpected council membership for {term['name']}")
        dropdown.append(
            {
                "id": mandate.id,
                "name": term["name"],
                "date": term["beginning"],
                "source": term["source"],
                **({"hasSessions": True} if term.get("has_sessions") else {}),
                **(
                    {"replacements": term["replacements"]} if replacements else {}
                ),
                **({"overviewOnly": True} if term.get("overview_only") else {}),
                **({"hasLists": True} if groups and term.get("overview_only") else {}),
                **(
                    {"listLabels": term["list_labels"]}
                    if term.get("list_labels")
                    else {}
                ),
                **(
                    {"listSource": term["list_source"]}
                    if term.get("list_source")
                    else {}
                ),
            }
        )
    return dropdown


def main():
    path = Path(__file__).with_name("komen_councils.json")
    terms = json.loads(path.read_text(encoding="utf-8"))
    dropdown = import_councils(terms)
    bodies_path = Path(__file__).with_name("komen_working_bodies_2022_2026.json")
    bodies = json.loads(bodies_path.read_text(encoding="utf-8"))
    import_working_bodies(bodies)
    print(
        "PARLASITE_ARCHIVED_COUNCIL_TERMS="
        + json.dumps(dropdown, ensure_ascii=False)
    )


@transaction.atomic
def import_working_bodies(bodies):
    council = Organization.objects.get(
        latest_name="Občinski svet Občine Komen", classification="house"
    )
    mandate = Mandate.objects.get(description="Občina Komen 2022–2026")
    end = mandate.ending
    if end is None:
        raise ValueError("Mandate ending is required to import working bodies")
    for body in bodies:
        start = local_midnight(body["appointed"])
        replacements = body.get("replacements", [])
        initial_members = set(body["members"])
        for replacement in replacements:
            outgoing_name = replacement["outgoing"]
            incoming_name = replacement["incoming"]
            last_day = local_midnight(replacement["last_day"])
            confirmed = local_midnight(replacement["confirmed"])
            if (
                outgoing_name not in initial_members
                or incoming_name in initial_members
                or not start <= last_day < confirmed
                or confirmed.date() > end.date()
            ):
                raise ValueError(f"Invalid replacement in {body['name']}")
        organization = named_record(
            OrganizationName,
            body["name"],
            classification=body["classification"],
            parent=council,
        )
        OrganizationMembership.objects.update_or_create(
            organization=council,
            member=organization,
            mandate=mandate,
            defaults={"start_time": start, "end_time": end},
        )
        Link.objects.get_or_create(
            organization=organization,
            url=body["url"],
            defaults={"name": "Uradna stran delovnega telesa"},
        )
        people = [
            (body["president"], "president", start, end),
            *[(name, "member", start, end) for name in body["members"]],
        ]
        desired_membership_ids = set()
        for person_name, role, person_start, person_end in people:
            membership, _ = PersonMembership.objects.update_or_create(
                organization=organization,
                mandate=mandate,
                member=named_record(PersonName, person_name),
                role=role,
                defaults={
                    "start_time": person_start,
                    "end_time": person_end,
                },
            )
            desired_membership_ids.add(membership.pk)
        for replacement in replacements:
            last_end = local_midnight(replacement["last_day"]) + timedelta(
                days=1, microseconds=-1
            )
            incoming_start = local_midnight(replacement["confirmed"])
            outgoing = named_record(PersonName, replacement["outgoing"])
            incoming = named_record(PersonName, replacement["incoming"])
            outgoing_membership, _ = PersonMembership.objects.update_or_create(
                organization=organization,
                mandate=mandate,
                member=outgoing,
                role="member",
                defaults={"start_time": start, "end_time": last_end},
            )
            incoming_membership, _ = PersonMembership.objects.update_or_create(
                organization=organization,
                mandate=mandate,
                member=incoming,
                role="member",
                defaults={"start_time": incoming_start, "end_time": end},
            )
            desired_membership_ids.update(
                (outgoing_membership.pk, incoming_membership.pk)
            )
            Link.objects.get_or_create(
                organization=organization,
                url=replacement["source"],
                defaults={"name": "Sklep o zamenjavi članstva"},
            )
        PersonMembership.objects.filter(
            organization=organization, mandate=mandate
        ).exclude(pk__in=desired_membership_ids).delete()
        Link.objects.get_or_create(
            organization=organization,
            url=body["source"],
            defaults={"name": "Sklep o imenovanju"},
        )
