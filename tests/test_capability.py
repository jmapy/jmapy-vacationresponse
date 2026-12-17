# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from jmapy.session import JMAPSession

from jmapy.capability.vacationresponse import (
    VacationResponse,
    VacationResponseAccountSettings,
    VacationResponseCapability,
    VacationResponseSessionSettings,
)
from jmapy.capability.vacationresponse import __all__ as exported
from tests.fakes import ACCOUNT, URN, FakeVacationResponseServer, run


def test_the_capability() -> None:
    assert VacationResponseCapability.URN == "urn:ietf:params:jmap:vacationresponse"
    assert set(VacationResponseCapability.DATA_TYPES) == {VacationResponse}
    assert set(exported) == {
        "VacationResponse",
        "VacationResponseAccountSettings",
        "VacationResponseCapability",
        "VacationResponseSessionSettings",
    }


def test_the_settings_are_empty() -> None:
    # Both objects are empty (RFC 8621, section 1.3.3), and a server that adds
    # to one is still read
    assert VacationResponseSessionSettings.model_validate({}).model_dump() == {}
    assert VacationResponseAccountSettings.model_validate({"x": 1}).model_dump() == {}


def test_the_session_runs_the_capability(
    server: FakeVacationResponseServer,
) -> None:
    async def scenario(session: JMAPSession) -> None:
        capability = session.capabilities[URN]
        assert isinstance(capability, VacationResponseCapability)
        assert capability.session is session
        assert isinstance(capability.settings, VacationResponseSessionSettings)
        assert capability.settings.model_dump() == {}
        assert capability.account_settings(ACCOUNT).model_dump() == {}
        # The session knows the type by its name, as the capability's
        assert session.type_registry["VacationResponse"] == URN
        assert session.primary_account(VacationResponseCapability) == ACCOUNT

    run(server, scenario)


def test_a_request_names_the_capability(
    server: FakeVacationResponseServer,
) -> None:
    # It needs no other capability than core's (RFC 8621, section 1.3.3)
    async def scenario(session: JMAPSession) -> None:
        _ = await session.execute(VacationResponse.get())

    run(server, scenario)
    assert server.api_requests[-1]["using"] == [
        "urn:ietf:params:jmap:core",
        "urn:ietf:params:jmap:vacationresponse",
    ]
