# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from collections.abc import Mapping
from typing import Any, ClassVar, Self, override

from jmapy.models import ID, UTCDate
from jmapy.orm import (
    DataType,
    GettableData,
    NullReference,
    Reference,
    SetResponse,
    SettableData,
)
from jmapy.orm.base import DEFAULT, DEFAULT_ACCOUNT, MethodChain
from jmapy.orm.set import Patch


class VacationResponse(GettableData, SettableData, DataType):  # pyright: ignore[reportUnsafeMultipleInheritance]
    """
    The automatic reply to mail that arrives while the user is away (RFC 8621, 8).

    An account has exactly one, whose id is ``"singleton"`` (section 8.1). While
    `is_enabled` is True, the server answers each message that arrives on or after
    `from_date` and before `to_date` with `subject` and the bodies, following the
    rules of RFC 3834 for automatic replies: not to mailing lists, and not to the
    same sender over and over. A None date leaves that end open.

    It is read with `get` and changed with `set`, by a patch of the properties to
    change. The server sets nothing itself: every property but `id` is the
    user's.
    """

    SINGLETON: ClassVar[ID] = "singleton"
    """The id of the account's one VacationResponse (RFC 8621, section 8.1)."""

    # No client ever creates one: there is exactly one, and a create is refused
    # with "singleton" (RFC 8620, section 5.3), so none can be passed to the
    # constructor. Change one with a patch.
    id: Reference[Self, ID] = Reference(ID, init=False)
    is_enabled: Reference[Self, bool] = Reference(bool, init=False)
    """Whether replies are sent to the messages that arrive between the dates."""
    from_date: NullReference[Self, UTCDate] = NullReference(UTCDate, init=False)
    """When replies start: None for at once."""
    to_date: NullReference[Self, UTCDate] = NullReference(UTCDate, init=False)
    """When replies stop, before which a message must arrive: None for never."""
    subject: NullReference[Self, str] = NullReference(str, init=False)
    """The replies' subject: None for one the server chooses."""
    text_body: NullReference[Self, str] = NullReference(str, init=False)
    """
    The replies' plain text: None for text the server makes from `html_body`,
    or for HTML alone. With both bodies None, the server writes a body.
    """
    html_body: NullReference[Self, str] = NullReference(str, init=False)
    """The replies' HTML: None for HTML made from `text_body`, or for text alone."""

    @override
    @classmethod
    def set(  # pyright: ignore[reportIncompatibleMethodOverride]
        cls,
        update: Mapping[ID, Patch[Self]],
        if_in_state: str | Reference[Any, str] | None = None,
        account_id: ID | Reference[Any, ID] | DEFAULT_ACCOUNT = DEFAULT,
    ) -> MethodChain[SetResponse[Self]]:
        """
        Change the vacation response: `update` maps ``"singleton"`` to a patch.

        That is all a ``VacationResponse/set`` can do. The one object can't be
        destroyed and no other created: the server refuses both with the SetError
        ``singleton`` (RFC 8620, section 5.3; RFC 8621, section 8.2). A patch of
        another id is ``notFound``, and one of `id` itself ``invalidProperties``.
        """
        return super().set(
            if_in_state=if_in_state,
            update=update,
            account_id=account_id,
        )
