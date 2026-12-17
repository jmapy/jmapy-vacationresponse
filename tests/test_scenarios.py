# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

"""What a program does with a vacation response, through a session on the fake."""

import asyncio
import datetime as dt
from typing import TYPE_CHECKING

import pytest
from jmapy.errors import JMAPYMethodError
from jmapy.session import JMAPSession

from jmapy.capability.vacationresponse import VacationResponse
from tests.fakes import (
    ACCOUNT,
    SHARED,
    URN,
    FakeVacationResponseServer,
    pushing,
    run,
)

if TYPE_CHECKING:
    from jmapy.orm.set import Patch

PARIS = dt.timezone(dt.timedelta(hours=1))


def test_a_new_account_is_not_away(server: FakeVacationResponseServer) -> None:
    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(VacationResponse.get())
        (vacation,) = response.expect_first().list
        assert vacation.id == VacationResponse.SINGLETON
        assert vacation.is_enabled is False
        assert (vacation.from_date, vacation.to_date) == (None, None)
        assert (vacation.subject, vacation.text_body, vacation.html_body) == (
            None,
            None,
            None,
        )

    run(server, scenario)


def test_go_away_for_the_holidays(server: FakeVacationResponseServer) -> None:
    # What a mail app's "out of office" page does: set the dates and the
    # message, in the user's time zone, and turn it on, then read it back
    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(
            VacationResponse.set(
                update={
                    VacationResponse.SINGLETON: {
                        VacationResponse.is_enabled: True,
                        VacationResponse.from_date: dt.datetime(
                            2026, 12, 19, 18, tzinfo=PARIS
                        ),
                        VacationResponse.to_date: dt.datetime(
                            2027, 1, 4, 8, tzinfo=PARIS
                        ),
                        VacationResponse.subject: "Away until 4 January",
                        VacationResponse.text_body: "Back on 4 January.",
                        VacationResponse.html_body: "<p>Back on 4 January.</p>",
                    },
                },
            ).then(lambda _: VacationResponse.get()),
        )
        changed, got = response.expect_all()
        assert changed.updated == {"singleton": None}
        assert changed.new_state != changed.old_state
        (vacation,) = got.list
        assert vacation.is_enabled is True
        # Kept in UTC (RFC 8620, section 1.4): the same moments
        assert vacation.from_date == dt.datetime(2026, 12, 19, 17, tzinfo=dt.UTC)
        assert vacation.to_date == dt.datetime(2027, 1, 4, 7, tzinfo=dt.UTC)
        assert vacation.subject == "Away until 4 January"
        assert vacation.html_body == "<p>Back on 4 January.</p>"

    run(server, scenario)
    assert server.vacation["fromDate"] == "2026-12-19T17:00:00Z"
    assert server.vacation["toDate"] == "2027-01-04T07:00:00Z"

    # Messages arriving on or after the start and before the end are answered
    # (RFC 8621, section 8)
    for moment, sender in [
        (dt.datetime(2026, 12, 19, 16, 59, tzinfo=dt.UTC), "early@example.net"),
        (dt.datetime(2026, 12, 19, 17, tzinfo=dt.UTC), "first@example.net"),
        (dt.datetime(2027, 1, 4, 6, 59, tzinfo=dt.UTC), "last@example.net"),
        (dt.datetime(2027, 1, 4, 7, tzinfo=dt.UTC), "late@example.net"),
    ]:
        server.now = moment
        server.deliver(sender, "Hello")
    assert [reply["to"] for reply in server.replies] == [
        "first@example.net",
        "last@example.net",
    ]
    assert server.replies[0] == {
        "to": "first@example.net",
        "subject": "Away until 4 January",
        "textBody": "Back on 4 January.",
        "htmlBody": "<p>Back on 4 January.</p>",
    }


def test_come_back_early(server: FakeVacationResponseServer) -> None:
    server.vacation.update(isEnabled=True, subject="Away")

    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(
            VacationResponse.set(
                update={"singleton": {VacationResponse.is_enabled: False}},
            ),
        )
        assert response.expect_first().updated == {"singleton": None}

    run(server, scenario)
    server.deliver("bob@example.net", "Hello")
    assert server.replies == []
    # The rest is kept for next time
    assert server.vacation["subject"] == "Away"


def test_away_from_now_until_turned_off(server: FakeVacationResponseServer) -> None:
    # With no dates, it is on at once and for as long as it is enabled; with no
    # subject or bodies, the server writes them (RFC 8621, section 8)
    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(
            VacationResponse.set(
                update={"singleton": {VacationResponse.is_enabled: True}},
            ),
        )
        assert response.expect_first().updated == {"singleton": None}

    run(server, scenario)
    server.now = dt.datetime(2099, 1, 1, tzinfo=dt.UTC)
    server.deliver("bob@example.net", "Lunch on Friday?")
    assert server.replies == [
        {
            "to": "bob@example.net",
            "subject": "Auto: Lunch on Friday?",
            "textBody": "I am away.",
            "htmlBody": None,
        },
    ]


def test_change_the_message_and_nothing_else(
    server: FakeVacationResponseServer,
) -> None:
    server.vacation.update(isEnabled=True, subject="Away", textBody="Old text")

    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(
            VacationResponse.set(
                update={"singleton": {VacationResponse.text_body: "New text"}},
            ).then(
                lambda _: VacationResponse.get(
                    properties=[VacationResponse.text_body, VacationResponse.subject],
                ),
            ),
        )
        _, got = response.expect_all()
        (vacation,) = got.list
        assert vacation.text_body == "New text"
        assert vacation.subject == "Away"

    run(server, scenario)
    # A patch changes what it names, and no more (RFC 8620, section 5.3)
    assert server.vacation["isEnabled"] is True


def test_a_change_only_in_the_state_it_was_read_in(
    server: FakeVacationResponseServer,
) -> None:
    # What a program does to not overwrite a change made elsewhere since it read
    async def scenario(session: JMAPSession) -> None:
        got = (await session.execute(VacationResponse.get())).expect_first()
        changed = (
            await session.execute(
                VacationResponse.set(
                    update={"singleton": {VacationResponse.subject: "Mine"}},
                    if_in_state=got.state,
                ),
            )
        ).expect_first()
        assert changed.old_state == got.state
        # Now the state it read is out of date (RFC 8620, section 5.3)
        with pytest.raises(JMAPYMethodError) as error:
            _ = (
                await session.execute(
                    VacationResponse.set(
                        update={"singleton": {VacationResponse.subject: "Stale"}},
                        if_in_state=got.state,
                    ),
                )
            ).expect_first()
        assert error.value.type == "stateMismatch"

    run(server, scenario)
    assert server.vacation["subject"] == "Mine"


def test_the_whole_object_can_be_sent_back(server: FakeVacationResponseServer) -> None:
    # A server-set property may be in an update if it is unchanged (RFC 8620,
    # section 5.3), so the object's own values can go back as they are
    async def scenario(session: JMAPSession) -> None:
        got = (await session.execute(VacationResponse.get())).expect_first()
        (vacation,) = got.list
        patch: Patch[VacationResponse] = {**vacation.to_dict(), "isEnabled": True}
        response = await session.execute(
            VacationResponse.set(update={vacation.id: patch}),
        )
        assert response.expect_first().updated == {"singleton": None}

    run(server, scenario)
    assert server.vacation["isEnabled"] is True


def test_dates_are_kept_to_the_second(server: FakeVacationResponseServer) -> None:
    # As Stalwart keeps them: the fraction of a second sent is dropped
    async def scenario(session: JMAPSession) -> None:
        start = dt.datetime(2026, 12, 19, 17, 0, 0, 250_000, tzinfo=dt.UTC)
        response = await session.execute(
            VacationResponse.set(
                update={"singleton": {VacationResponse.from_date: start}},
            ).then(lambda _: VacationResponse.get()),
        )
        _, got = response.expect_all()
        (vacation,) = got.list
        assert vacation.from_date == start.replace(microsecond=0)

    run(server, scenario)
    assert server.calls("VacationResponse/set")[0]["update"] == {
        "singleton": {"fromDate": "2026-12-19T17:00:00.250000Z"},
    }


def test_there_is_no_other_vacation_response(
    server: FakeVacationResponseServer,
) -> None:
    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(
            VacationResponse.get(ids=["singleton", "other"]),
        )
        got = response.expect_first()
        assert [vacation.id for vacation in got.list] == ["singleton"]
        assert got.not_found == ["other"]

        # A patch of any other id is notFound (RFC 8620, section 5.3)
        response = await session.execute(
            VacationResponse.set(
                update={"other": {VacationResponse.is_enabled: True}},
            ),
        )
        refused = response.expect_first().not_updated
        assert refused is not None
        assert refused["other"].type == "notFound"

    run(server, scenario)
    assert server.vacation["isEnabled"] is False


def test_none_is_created_and_the_one_is_not_destroyed(
    server: FakeVacationResponseServer,
) -> None:
    # The library has no way to ask, as the server would refuse: there is
    # exactly one (RFC 8621, section 8.1), and a create or destroy is refused
    # with "singleton" (RFC 8620, section 5.3). The standard /set asks anyway.
    standard_set = super(VacationResponse, VacationResponse).set

    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(
            standard_set(create={"v": VacationResponse()}),
        )
        refused = response.expect_first().not_created
        assert refused is not None
        assert refused["v"].type == "singleton"

        response = await session.execute(standard_set(destroy=["singleton"]))
        refused = response.expect_first().not_destroyed
        assert refused is not None
        assert refused["singleton"].type == "singleton"

    run(server, scenario)
    assert server.states["VacationResponse"] == 0


def test_the_id_cannot_change(server: FakeVacationResponseServer) -> None:
    # `id` is immutable and server-set (RFC 8621, section 8)
    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(
            VacationResponse.set(
                update={
                    "singleton": {
                        VacationResponse.id: "mine",
                        VacationResponse.is_enabled: True,
                    },
                },
            ),
        )
        refused = response.expect_first().not_updated
        assert refused is not None
        assert refused["singleton"].type == "invalidProperties"
        assert refused["singleton"].properties == ["id"]

    run(server, scenario)
    # Nothing of the patch is applied
    assert server.vacation["isEnabled"] is False


@pytest.mark.parametrize(
    ("name", "value"),
    [
        # Boolean, not Boolean|null (RFC 8621, section 8). Stalwart takes null.
        ("isEnabled", None),
        ("isEnabled", "yes"),
        ("subject", 5),
        # A UTCDate is written with a Z (RFC 8620, section 1.4). Stalwart takes
        # another offset, and converts it.
        ("fromDate", "2026-12-20T00:00:00+01:00"),
        ("toDate", "2026-12-20"),
        ("replyDays", 7),
    ],
)
def test_a_value_of_the_wrong_type_is_refused(
    server: FakeVacationResponseServer,
    name: str,
    value: object,
) -> None:
    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(
            VacationResponse.set(update={"singleton": {name: value}}),
        )
        refused = response.expect_first().not_updated
        assert refused is not None
        assert refused["singleton"].type == "invalidProperties"
        assert refused["singleton"].properties == [name]

    run(server, scenario)


def test_a_shared_account_may_have_none(server: FakeVacationResponseServer) -> None:
    # An account may have mail and no vacation response: its accountCapabilities
    # don't name the capability (RFC 8621, section 1.4)
    async def scenario(session: JMAPSession) -> None:
        assert URN in session.accounts[ACCOUNT].account_capabilities
        assert URN not in session.accounts[SHARED].account_capabilities
        with pytest.raises(JMAPYMethodError) as error:
            _ = (
                await session.execute(VacationResponse.get(account_id=SHARED))
            ).expect_first()
        assert error.value.type == "accountNotSupportedByMethod"

    run(server, scenario)


def test_hear_of_a_change_made_elsewhere(server: FakeVacationResponseServer) -> None:
    # The server pushes the type's new state (RFC 8621, section 1.5). There is
    # no /changes: a program that hears of one reads the object again.
    async def scenario(session: JMAPSession) -> None:
        async with session.state_changes(VacationResponse) as changes:
            await pushing(session)
            server.change_elsewhere(subject="Changed on the phone")
            async with asyncio.timeout(5):
                change = await anext(changes)
        assert change.changed == {ACCOUNT: {"VacationResponse": "1"}}
        response = await session.execute(VacationResponse.get())
        (vacation,) = response.expect_first().list
        assert vacation.subject == "Changed on the phone"

    run(server, scenario)
    assert server.event_requests[0]["types"] == "VacationResponse"


def test_on_stalwart_a_change_is_pushed_as_sieve_scripts(
    server: FakeVacationResponseServer,
) -> None:
    # Stalwart keeps the vacation response as a Sieve script, and pushes its
    # changes under SieveScript, with the state VacationResponse/set gave
    server.pushes_as["VacationResponse"] = "SieveScript"

    async def scenario(session: JMAPSession) -> None:
        async with session.state_changes(VacationResponse, "SieveScript") as changes:
            await pushing(session)
            response = await session.execute(
                VacationResponse.set(
                    update={"singleton": {VacationResponse.is_enabled: True}},
                ),
            )
            async with asyncio.timeout(5):
                change = await anext(changes)
        new_state = response.expect_first().new_state
        assert change.changed == {ACCOUNT: {"SieveScript": new_state}}

    run(server, scenario)
