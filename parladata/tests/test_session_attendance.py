from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from parlacards.serializers.cards.cards import SessionAttendanceCardSerializer


class _Memberships(list):
    def filter(self, **kwargs):
        return self

    def select_related(self, *args):
        return self


class _Organizations:
    def filter(self, **kwargs):
        return self

    def first(self):
        return SimpleNamespace(pk=10, classification="house")


def test_historical_membership_keeps_person_slug():
    former = SimpleNamespace(
        id=42,
        slug="42-nekdanji-svetnik",
        versionable_property_value_on_date=lambda *args: "Nekdanji svetnik",
    )
    membership = SimpleNamespace(member=former, member_id=42, on_behalf_of=None)
    session = SimpleNamespace(
        organizations=_Organizations(),
        start_time=datetime(2024, 1, 1),
        mandate=SimpleNamespace(),
        minutes_attendance={
            "opening_present": ["Nekdanji svetnik"],
            "absent": [],
            "late": [],
            "left_early": [],
            "partial_reasons": {},
        },
    )
    request = SimpleNamespace()
    memberships = _Memberships([membership])

    person_serializer = lambda *args, **kwargs: SimpleNamespace(data={"slug": None})
    with patch(
        "parlacards.serializers.cards.cards.PersonMembership.valid_at",
        return_value=memberships,
    ), patch(
        "parlacards.serializers.cards.cards.CommonPersonSerializer",
        side_effect=person_serializer,
    ):
        result = SessionAttendanceCardSerializer(
            context={"request": request, "request_date": datetime(2024, 1, 1)}
        ).get_results(session)

    assert result["people"][0]["slug"] == former.slug
