# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from typing import ClassVar

from jmapy.capability.base import CapabilityType
from jmapy.orm import DataType
from jmapy.session import JMAPSession
from pydantic import BaseModel

from jmapy.capability.vacationresponse.vacation_response import VacationResponse

__all__ = (
    "VacationResponse",
    "VacationResponseAccountSettings",
    "VacationResponseCapability",
    "VacationResponseSessionSettings",
)


class VacationResponseSessionSettings(BaseModel):
    """Its object in the session's capabilities: empty (RFC 8621, section 1.3.3)."""


class VacationResponseAccountSettings(BaseModel):
    """Its object in an account's accountCapabilities: empty (RFC 8621, 1.3.3)."""


class VacationResponseCapability[S: JMAPSession](
    CapabilityType[
        S,
        VacationResponseSessionSettings,
        VacationResponseAccountSettings,
    ]
):
    """
    The JMAP Vacation Response capability (RFC 8621, section 8).

    Its URN is ``urn:ietf:params:jmap:vacationresponse``. A session started with
    it can read and change an account's `VacationResponse`, the automatic reply
    to mail that arrives while the user is away. It needs no other capability.

    Only the accounts whose ``accountCapabilities`` name the URN have one: a
    shared account may have mail and no vacation response (section 1.4), and the
    server answers ``accountNotSupportedByMethod`` for it. The capability has no
    settings: both of its objects in the session resource are empty.
    """

    URN: ClassVar[str] = "urn:ietf:params:jmap:vacationresponse"
    SessionInformation: ClassVar[type[BaseModel]] = VacationResponseSessionSettings
    AccountInformation: ClassVar[type[BaseModel]] = VacationResponseAccountSettings
    # Each type the session sends a request about names this capability in it.
    DATA_TYPES: Sequence[type[DataType]] = (VacationResponse,)

    def __init__(self, session: S) -> None:  # pyright: ignore[reportMissingSuperCall]
        self.session: S = session

    @asynccontextmanager
    async def lifespan(self) -> AsyncGenerator[None]:
        yield
