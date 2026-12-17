# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

import datetime as dt

import pytest
from jmapy.orm import GetResponse, SetResponse
from jmapy.orm.base import DEFAULT
from pydantic import TypeAdapter, ValidationError

from jmapy.capability.vacationresponse.vacation_response import VacationResponse

# What each method sends.


def test_get_asks_for_the_one_object() -> None:
    # A null `ids` fetches every object, and there is one (RFC 8621, 8.1)
    (call,) = VacationResponse.get().calls
    assert call.method_name == "VacationResponse/get"
    assert call.resp_cls is GetResponse[VacationResponse]
    assert call.args == {"accountId": DEFAULT, "ids": None}


def test_get_by_its_id_and_some_properties() -> None:
    (call,) = VacationResponse.get(
        ids=[VacationResponse.SINGLETON],
        properties=[VacationResponse.is_enabled, VacationResponse.to_date],
        account_id="u1",
    ).calls
    assert call.args == {
        "accountId": "u1",
        "ids": ["singleton"],
        "properties": ["isEnabled", "toDate"],
    }


def test_the_singleton_has_the_id_of_the_rfc() -> None:
    # "There is only ever one VacationResponse object, and its id is
    # "singleton"" (RFC 8621, section 8)
    assert VacationResponse.SINGLETON == "singleton"


def test_every_property_has_its_name_in_the_rfc() -> None:
    # The property names of RFC 8621, section 8, in its order
    properties = [
        VacationResponse.id,
        VacationResponse.is_enabled,
        VacationResponse.from_date,
        VacationResponse.to_date,
        VacationResponse.subject,
        VacationResponse.text_body,
        VacationResponse.html_body,
    ]
    (call,) = VacationResponse.get(properties=properties).calls
    assert call.args["properties"] == [
        "id",
        "isEnabled",
        "fromDate",
        "toDate",
        "subject",
        "textBody",
        "htmlBody",
    ]


def test_set_sends_a_patch_of_the_singleton() -> None:
    (call,) = VacationResponse.set(
        update={
            "singleton": {
                VacationResponse.is_enabled: True,
                VacationResponse.subject: "Out of office",
                VacationResponse.text_body: "Back on Monday.",
                VacationResponse.html_body: None,
            },
        },
    ).calls
    assert call.method_name == "VacationResponse/set"
    assert call.resp_cls is SetResponse[VacationResponse]
    assert call.args == {
        "accountId": DEFAULT,
        "update": {
            "singleton": {
                "isEnabled": True,
                "subject": "Out of office",
                "textBody": "Back on Monday.",
                "htmlBody": None,
            },
        },
    }


def test_set_in_a_state_and_an_account() -> None:
    (call,) = VacationResponse.set(
        {"singleton": {"isEnabled": False}},
        if_in_state="sae",
        account_id="u1",
    ).calls
    assert call.args == {
        "accountId": "u1",
        "ifInState": "sae",
        "update": {"singleton": {"isEnabled": False}},
    }


def test_dates_are_sent_in_utc() -> None:
    # A UTCDate is in UTC, written with a Z (RFC 8620, section 1.4), whatever
    # the offset of the datetime given
    paris = dt.timezone(dt.timedelta(hours=1))
    (call,) = VacationResponse.set(
        update={
            "singleton": {
                VacationResponse.from_date: dt.datetime(2026, 12, 21, tzinfo=paris),
                VacationResponse.to_date: dt.datetime(2027, 1, 4, 9, tzinfo=dt.UTC),
            },
        },
    ).calls
    assert call.args["update"] == {
        "singleton": {
            "fromDate": "2026-12-20T23:00:00Z",
            "toDate": "2027-01-04T09:00:00Z",
        },
    }


def test_clearing_the_dates_sends_null() -> None:
    # A null date leaves that end open (RFC 8621, section 8)
    (call,) = VacationResponse.set(
        update={
            "singleton": {
                VacationResponse.from_date: None,
                VacationResponse.to_date: None,
            },
        },
    ).calls
    assert call.args["update"] == {"singleton": {"fromDate": None, "toDate": None}}


def test_a_date_without_a_time_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        _ = VacationResponse.set(
            update={"singleton": {VacationResponse.to_date: dt.datetime(2027, 1, 4)}},  # noqa: DTZ001
        )


def test_set_can_neither_create_nor_destroy() -> None:
    # There is exactly one VacationResponse (RFC 8621, section 8.1): a create or
    # a destroy is refused with "singleton" (RFC 8620, section 5.3), so the
    # method has neither
    with pytest.raises(TypeError):
        _ = VacationResponse.set(create={"v": VacationResponse()})  # pyright: ignore[reportCallIssue, reportUnknownVariableType]
    with pytest.raises(TypeError):
        _ = VacationResponse.set(destroy=["singleton"])  # pyright: ignore[reportCallIssue, reportUnknownVariableType]


def test_no_other_method() -> None:
    # RFC 8621, section 8 defines /get and /set, and no /changes or /query
    for method in ("changes", "query", "query_changes", "copy"):
        assert not hasattr(VacationResponse, method)


# What the models read.

STALWART_NEW = {
    "id": "singleton",
    "isEnabled": False,
    "fromDate": None,
    "toDate": None,
    "subject": None,
    "textBody": None,
    "htmlBody": None,
}
"""
A new account's VacationResponse, as Stalwart 1.3.0 and 0.16.27 answered
VacationResponse/get (2026-12-16).
"""

STALWART_AWAY = {
    "id": "singleton",
    "isEnabled": True,
    "fromDate": "2026-12-20T00:00:00Z",
    "toDate": "2027-01-04T00:00:00Z",
    "subject": "Away until January",
    "textBody": "I am away until 4 January.",
    "htmlBody": "<p>I am away until 4 January.</p>",
}
"""The same after an update of every property."""


def test_read_a_new_accounts_vacation_response() -> None:
    answer = TypeAdapter(GetResponse[VacationResponse]).validate_python(
        {"accountId": "b", "state": "n", "list": [STALWART_NEW], "notFound": []},
    )
    (vacation,) = answer.list
    assert answer.state == "n"
    assert vacation.id == "singleton"
    assert vacation.is_enabled is False
    assert (vacation.from_date, vacation.to_date) == (None, None)
    assert vacation.subject is None
    assert (vacation.text_body, vacation.html_body) == (None, None)


def test_read_a_vacation_response_with_everything_set() -> None:
    answer = TypeAdapter(GetResponse[VacationResponse]).validate_python(
        {"accountId": "b", "state": "sae", "list": [STALWART_AWAY], "notFound": []},
    )
    (vacation,) = answer.list
    assert vacation.is_enabled is True
    assert vacation.from_date == dt.datetime(2026, 12, 20, tzinfo=dt.UTC)
    assert vacation.to_date == dt.datetime(2027, 1, 4, tzinfo=dt.UTC)
    assert vacation.subject == "Away until January"
    assert vacation.text_body == "I am away until 4 January."
    assert vacation.html_body == "<p>I am away until 4 January.</p>"


def test_read_some_properties() -> None:
    # Stalwart's answer to properties ["isEnabled", "subject"]: those and the id
    answer = TypeAdapter(GetResponse[VacationResponse]).validate_python(
        {
            "accountId": "b",
            "state": "n",
            "list": [{"isEnabled": False, "subject": None, "id": "singleton"}],
            "notFound": ["other"],
        },
    )
    (vacation,) = answer.list
    assert vacation.is_enabled is False
    assert vacation.subject is None
    assert answer.not_found == ["other"]
    # One not asked for: a nullable property reads as None
    assert vacation.value_of(VacationResponse.to_date) is None


def test_read_a_property_the_rfc_doesnt_define() -> None:
    answer = TypeAdapter(GetResponse[VacationResponse]).validate_python(
        {
            "accountId": "b",
            "state": "n",
            "list": [{**STALWART_NEW, "x-replyDays": 7}],
            "notFound": [],
        },
    )
    (vacation,) = answer.list
    assert vacation.is_enabled is False
    assert vacation.to_dict()["x-replyDays"] == 7


def test_a_date_must_be_a_date() -> None:
    with pytest.raises(ValidationError):
        _ = TypeAdapter(GetResponse[VacationResponse]).validate_python(
            {
                "accountId": "b",
                "state": "n",
                "list": [{**STALWART_NEW, "fromDate": "tomorrow"}],
                "notFound": [],
            },
        )


def test_read_an_update_as_stalwart_answers_it() -> None:
    # The updated object is null: the server changed nothing the patch didn't
    # say (RFC 8620, section 5.3). Stalwart leaves out the empty maps.
    answer = TypeAdapter(SetResponse[VacationResponse]).validate_python(
        {
            "accountId": "b",
            "oldState": "n",
            "newState": "sae",
            "updated": {"singleton": None},
        },
    )
    assert answer.old_state == "n"
    assert answer.new_state == "sae"
    assert answer.updated == {"singleton": None}
    assert answer.not_updated is None


def test_read_an_update_with_every_map_null() -> None:
    # As RFC 8620, section 5.3 writes an answer: each empty map null
    answer = TypeAdapter(SetResponse[VacationResponse]).validate_python(
        {
            "accountId": "b",
            "oldState": "n",
            "newState": "sae",
            "created": None,
            "updated": {"singleton": None},
            "destroyed": None,
            "notCreated": None,
            "notUpdated": None,
            "notDestroyed": None,
        },
    )
    assert answer.updated == {"singleton": None}
    assert (answer.created, answer.destroyed) == (None, None)


def test_read_the_refusals_stalwart_gives() -> None:
    # As Stalwart 1.3.0 and 0.16.27 answered (2026-12-16)
    answer = TypeAdapter(SetResponse[VacationResponse]).validate_python(
        {
            "accountId": "b",
            "oldState": "sae",
            "newState": "sae",
            "notCreated": {
                "v1": {
                    "type": "singleton",
                    "description": "Singletons cannot be created or destroyed.",
                },
            },
            "notUpdated": {
                "singleton": {
                    "type": "invalidProperties",
                    "description": "The id property is immutable.",
                    "properties": ["id"],
                },
                "other": {"type": "notFound", "description": "ID not found."},
            },
            "notDestroyed": {
                "singleton": {
                    "type": "singleton",
                    "description": "Singletons cannot be created or destroyed.",
                },
            },
        },
    )
    assert answer.not_created is not None
    assert answer.not_created["v1"].type == "singleton"
    assert answer.not_updated is not None
    assert answer.not_updated["singleton"].type == "invalidProperties"
    assert answer.not_updated["singleton"].properties == ["id"]
    assert answer.not_updated["other"].type == "notFound"
    assert answer.not_destroyed is not None
    assert answer.not_destroyed["singleton"].type == "singleton"
