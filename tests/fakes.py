# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

"""
A fake JMAP server with the JMAP Vacation Response capability, for the scenarios.

`FakeVacationResponseServer` keeps one account's VacationResponse in memory.
`serve` runs it on 127.0.0.1, so jmapy's own session and request code sends it
the requests this library builds, as it would to a real server. It answers the
two methods of RFC 8621, section 8: VacationResponse/get and /set. Like a real
server it wants basic auth on every endpoint, refuses a method whose capability
the request doesn't name in `using`, and refuses arguments and properties it
doesn't know, so a misspelt property name fails a test. It pushes the type's new
state over its event source at each change, as RFC 8621, section 1.5 requires.

The account has exactly one VacationResponse, "singleton" (section 8.1), and the
server applies the rules of RFC 8620's /set to it: a create or a destroy is
refused with "singleton", a patch of another id with notFound, a patch that
changes `id`, or gives a property a value of the wrong type, with
invalidProperties. A second account, SHARED, has core alone, as a shared account
may have mail and no vacation response (section 1.4): a call in it is
accountNotSupportedByMethod. `deliver` stages a message arriving, and `replies`
records the vacation responses the server sends, by the rule of section 8: while
enabled, to a message that arrives on or after `fromDate` and before `toDate`.
It doesn't apply RFC 3834's limits on repeated replies.

It follows the RFC where Stalwart 0.16 and 1.3 (seen 2026-12-16) accept more:
Stalwart takes `isEnabled: null` (and stores false), a date at another offset
than Z (and converts it), and ignores an unknown name in /get's `properties` or
an unknown argument. The fake refuses each.

Where the RFC leaves a choice, or Stalwart departs from it in what it sends, it
does as Stalwart does:

- A new account's VacationResponse is disabled, with every other property null.
- A reply to a message has the subject "Auto: " and the message's own when
  `subject` is null, and the body "I am away." when both bodies are.
- A /set answer leaves out `created`, `notUpdated` and the others when empty.
- A destroy of any id, not only "singleton", is refused with "singleton".
- A date is kept to the second: the fraction of one is dropped.
- Stalwart keeps the vacation response as a Sieve script, and pushes its changes
  as those of SieveScript, with the same state, never as VacationResponse:
  `pushes_as["VacationResponse"] = "SieveScript"` has the fake do the same.
"""

import asyncio
import datetime as dt
import json
import re
from collections.abc import AsyncGenerator, Callable, Collection, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, cast

from aiohttp import encode_basic_auth, web
from aiohttp.test_utils import TestServer
from jmapy.auth import BasicLogin
from jmapy.capability.base import CapabilityType
from jmapy.session import JMAPSession, start_session

from jmapy.capability.vacationresponse import VacationResponseCapability

type JSON = dict[str, Any]

ACCOUNT = "a1"
SHARED = "a2"
"""An account shared with the user, without the capability (RFC 8621, 1.4)."""
EMAIL = "alice@example.com"
PASSWORD = "hunter2"  # noqa: S105
CORE_URN = "urn:ietf:params:jmap:core"
URN = VacationResponseCapability.URN

NOW = dt.datetime(2026, 10, 7, 9, 30, tzinfo=dt.UTC)
"""The server's clock, which a test moves by setting `server.now`."""

CORE_SETTINGS: JSON = {
    "maxSizeUpload": 50_000_000,
    "maxConcurrentUpload": 4,
    "maxSizeRequest": 10_000_000,
    "maxConcurrentRequests": 4,
    "maxCallsInRequest": 16,
    "maxObjectsInGet": 500,
    "maxObjectsInSet": 500,
    "collationAlgorithms": ["i;ascii-casemap"],
}

SESSION_SETTINGS: JSON = {}
"""The capability's object in the session's capabilities: empty (RFC 8621, 1.3.3)."""

ACCOUNT_SETTINGS: JSON = {}
"""The capability's object in accountCapabilities: empty (RFC 8621, 1.3.3)."""

CAPABILITIES: JSON = {CORE_URN: CORE_SETTINGS, URN: SESSION_SETTINGS}
"""Every capability the server has, with its object in the session resource."""

ACCOUNT_CAPABILITIES: JSON = {CORE_URN: {}, URN: ACCOUNT_SETTINGS}
"""The same for the account, with each one's object in its accountCapabilities."""

TYPES: tuple[str, ...] = ("VacationResponse",)
"""The data types the server keeps objects of, by name."""

SINGLETON = "singleton"
"""The id of an account's one VacationResponse (RFC 8621, section 8.1)."""

STRING_OR_NULL = (str, type(None))
DATE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z")
"""A UTCDate: in UTC, written with a Z (RFC 8620, section 1.4)."""


def _is_date_or_null(value: object) -> bool:
    return value is None or (isinstance(value, str) and bool(DATE.fullmatch(value)))


# The properties of a VacationResponse (RFC 8621, section 8), each with whether
# a value is one it may have. `id` is the server's.
VACATION_PROPERTIES: dict[str, Callable[[object], bool]] = {
    "id": lambda value: value == SINGLETON,
    "isEnabled": lambda value: isinstance(value, bool),
    "fromDate": _is_date_or_null,
    "toDate": _is_date_or_null,
    "subject": lambda value: isinstance(value, STRING_OR_NULL),
    "textBody": lambda value: isinstance(value, STRING_OR_NULL),
    "htmlBody": lambda value: isinstance(value, STRING_OR_NULL),
}

VACATION_DEFAULTS: JSON = {
    "isEnabled": False,
    "fromDate": None,
    "toDate": None,
    "subject": None,
    "textBody": None,
    "htmlBody": None,
}
"""An account's VacationResponse until the user changes it, as Stalwart's is."""

DEFAULT_SUBJECT = "Auto: {subject}"
"""
The subject the server gives a reply when `subject` is null (section 8), as
Stalwart does: the subject of the message it answers, after "Auto: ".
"""

DEFAULT_BODY = "I am away."
"""The body the server writes when both bodies are null (section 8), Stalwart's."""

# The arguments of the standard methods (RFC 8620, section 5). A method is given
# no others, unless the specification adds some: see `_only`.
GET_ARGS = frozenset({"ids", "properties"})
SET_ARGS = frozenset({"ifInState", "create", "update", "destroy"})


class MethodError(Exception):
    """A method call's error response (RFC 8620, section 3.6.2)."""

    def __init__(self, kind: str, description: str | None = None) -> None:
        super().__init__(kind)
        self.kind: str = kind
        self.description: str | None = description

    def response(self) -> JSON:
        answer: JSON = {"type": self.kind}
        if self.description is not None:
            answer["description"] = self.description
        return answer


@dataclass
class Call:
    """One method call, as the function that answers it is given it."""

    args: JSON
    """Its arguments, each result reference replaced by the value it names."""


type Method = Callable[[Call], JSON]
"""A method: the call in, its response out. MethodError to refuse it."""


@dataclass
class _Stream:
    """An open event stream: the types it pushes (all if None), and what to send."""

    types: set[str] | None
    close_after_state: bool
    queue: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)


class FakeVacationResponseServer:
    """An in-memory JMAP server with the capability, for one account: EMAIL's."""

    def __init__(self) -> None:
        self.now: dt.datetime = NOW
        self.objects: dict[str, dict[str, JSON]] = {
            "VacationResponse": {SINGLETON: {"id": SINGLETON, **VACATION_DEFAULTS}},
        }
        self.states: dict[str, int] = dict.fromkeys(TYPES, 0)
        self.pushes_as: dict[str, str] = {}
        """
        The name a type's changes are pushed under, where it isn't the type's own.
        Stalwart pushes VacationResponse's as SieveScript's.
        """
        self.replies: list[JSON] = []
        """Each vacation response the server sent: to whom, and what it said."""
        self.api_requests: list[JSON] = []
        """Every API request body, as the server got it."""
        self.event_requests: list[dict[str, str]] = []
        """The query of every request for the event source."""
        self._streams: list[_Stream] = []

    @property
    def vacation(self) -> JSON:
        """The account's VacationResponse, as the server keeps it."""
        return self.objects["VacationResponse"][SINGLETON]

    def calls(self, method: str) -> list[JSON]:
        """Return the arguments of every call of `method` the server got."""
        return [
            args
            for request in self.api_requests
            for name, args, _ in cast(
                "list[tuple[str, JSON, str]]",
                request["methodCalls"],
            )
            if name == method
        ]

    def change_elsewhere(self, **properties: object) -> None:
        """Change the VacationResponse as another client would, by JMAP names."""
        self.vacation.update(properties)
        self._changed("VacationResponse")

    def deliver(self, sender: str, subject: str) -> None:
        """
        Have a message from `sender` arrive now, and answer it if the user is away.

        It is answered if the VacationResponse is enabled, `now` is on or after
        its `fromDate` and before its `toDate`, each if it has one (RFC 8621,
        section 8). A null subject, or both bodies null, the server fills in.
        """
        vacation = self.vacation
        start = cast("str | None", vacation["fromDate"])
        end = cast("str | None", vacation["toDate"])
        if not vacation["isEnabled"]:
            return
        if start is not None and self.now < dt.datetime.fromisoformat(start):
            return
        if end is not None and self.now >= dt.datetime.fromisoformat(end):
            return
        text = cast("str | None", vacation["textBody"])
        html = cast("str | None", vacation["htmlBody"])
        self.replies.append(
            {
                "to": sender,
                "subject": vacation["subject"]
                or DEFAULT_SUBJECT.format(subject=subject),
                "textBody": DEFAULT_BODY if text is None and html is None else text,
                "htmlBody": html,
            }
        )

    def hang_up(self) -> None:
        """End every open event stream."""
        for stream in self._streams:
            stream.queue.put_nowait(None)

    def _changed(self, data_type: str) -> None:
        """
        Note a change to an object of `data_type`, once `self.objects` has it.

        The type's state moves on by one, and the new state is pushed to those
        listening for it, under the name it is pushed as.
        """
        self.states[data_type] += 1
        name = self.pushes_as.get(data_type, data_type)
        state = str(self.states[data_type])
        change = {"@type": "StateChange", "changed": {ACCOUNT: {name: state}}}
        for stream in self._streams:
            if stream.types is None or name in stream.types:
                stream.queue.put_nowait(json.dumps(change))

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._auth])
        _ = app.router.add_get("/.well-known/jmap", self._session)
        _ = app.router.add_post("/api", self._api)
        _ = app.router.add_get("/events", self._events)
        return app

    @web.middleware
    async def _auth(
        self,
        request: web.Request,
        handler: Callable[[web.Request], Any],
    ) -> web.StreamResponse:
        if request.headers.get("Authorization") != encode_basic_auth(EMAIL, PASSWORD):
            return web.Response(status=401)
        return cast("web.StreamResponse", await handler(request))

    async def _session(self, request: web.Request) -> web.Response:
        base = str(request.url.origin())
        return web.json_response(
            {
                "capabilities": CAPABILITIES,
                "accounts": {
                    ACCOUNT: {
                        "name": EMAIL,
                        "isPersonal": True,
                        "isReadOnly": False,
                        "accountCapabilities": ACCOUNT_CAPABILITIES,
                    },
                    SHARED: {
                        "name": "shared@example.com",
                        "isPersonal": False,
                        "isReadOnly": False,
                        "accountCapabilities": {CORE_URN: {}},
                    },
                },
                "primaryAccounts": dict.fromkeys(CAPABILITIES, ACCOUNT),
                "username": EMAIL,
                "apiUrl": f"{base}/api",
                "downloadUrl": (
                    f"{base}/download/{{accountId}}/{{blobId}}/{{name}}?accept={{type}}"
                ),
                "uploadUrl": f"{base}/upload/{{accountId}}/",
                "eventSourceUrl": (
                    f"{base}/events?types={{types}}&closeafter={{closeafter}}"
                    "&ping={ping}"
                ),
                "state": "s1",
            },
        )

    async def _api(self, request: web.Request) -> web.Response:
        body = cast("JSON", await request.json())
        self.api_requests.append(body)
        using = set(cast("list[str]", body["using"]))
        if unknown := using - set(CAPABILITIES):
            # The whole request is refused (RFC 8620, section 3.6.1)
            return web.json_response(
                {
                    "type": "urn:ietf:params:jmap:error:unknownCapability",
                    "status": 400,
                    "detail": f"Unknown capabilities: {', '.join(sorted(unknown))}",
                },
                status=400,
                content_type="application/problem+json",
            )
        responses: list[list[object]] = []
        for name, args, call_id in cast(
            "list[tuple[str, JSON, str]]",
            body["methodCalls"],
        ):
            try:
                answers = self._call(name, args, responses, using)
            except MethodError as error:
                answers = [("error", error.response())]
            responses.extend([answer, data, call_id] for answer, data in answers)
        return web.json_response({"methodResponses": responses, "sessionState": "s1"})

    def _call(
        self,
        name: str,
        args: JSON,
        responses: list[list[object]],
        using: set[str],
    ) -> list[tuple[str, JSON]]:
        # RFC 8621, sections 8.1 and 8.2
        methods: dict[str, tuple[str, Method]] = {
            "VacationResponse/get": (
                URN,
                self._get("VacationResponse", VACATION_PROPERTIES),
            ),
            "VacationResponse/set": (URN, self._set_vacation),
        }
        capability, method = methods.get(name, (None, None))
        # Without the method's capability in `using`, the server acts as if it had
        # no such method (RFC 8620, section 1.8)
        if method is None or capability not in using:
            raise MethodError(kind="unknownMethod")
        call = Call(_resolve(args, responses))
        account = call.args.get("accountId")
        if account == SHARED:
            # It hasn't the capability in its accountCapabilities (RFC 8621,
            # section 1.4; RFC 8620, section 3.6.2)
            raise MethodError(kind="accountNotSupportedByMethod")
        if account != ACCOUNT:
            raise MethodError(kind="accountNotFound")
        return [(name, {"accountId": ACCOUNT, **method(call)})]

    def _get(self, data_type: str, properties: Collection[str]) -> Method:
        """Answer the /get of `data_type`, which has `properties` (RFC 8620, 5.1)."""

        def get(call: Call) -> JSON:
            return _get_result(
                self.objects[data_type],
                call.args,
                state=self.states[data_type],
                known=properties,
            )

        return get

    def _set_vacation(self, call: Call) -> JSON:
        """Answer VacationResponse/set (RFC 8621, section 8.2; RFC 8620, 5.3)."""
        old_state = self.states["VacationResponse"]
        _begin_set(call.args, old_state)
        outcome = SetOutcome()
        # There is exactly one, so none can be made, nor that one destroyed
        # (RFC 8621, section 8.1; RFC 8620, section 5.3). Stalwart gives the same
        # error for an id that isn't the singleton's.
        singleton = Refused(
            kind="singleton",
            description="Singletons cannot be created or destroyed.",
        ).response()
        for creation_id in cast("dict[str, JSON]", call.args.get("create") or {}):
            outcome.not_created[creation_id] = singleton
        for object_id, patch in cast(
            "dict[str, JSON]",
            call.args.get("update") or {},
        ).items():
            if object_id != SINGLETON:
                outcome.not_updated[object_id] = Refused(kind="notFound").response()
                continue
            try:
                patched = _patch_vacation(self.vacation, patch)
            except Refused as refused:
                outcome.not_updated[object_id] = refused.response()
                continue
            self.objects["VacationResponse"][SINGLETON] = patched
            self._changed("VacationResponse")
            # The server changed nothing the patch didn't say
            outcome.updated[object_id] = None
        for object_id in cast("list[str]", call.args.get("destroy") or []):
            outcome.not_destroyed[object_id] = singleton
        return _set_result(old_state, self.states["VacationResponse"], outcome)

    # The event source, which pushes each change (RFC 8620, section 7.3).

    async def _events(self, request: web.Request) -> web.StreamResponse:
        self.event_requests.append(dict(request.query))
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        _ = await response.prepare(request)
        types = request.query["types"]
        stream = _Stream(
            None if types == "*" else set(types.split(",")),
            close_after_state=request.query["closeafter"] == "state",
        )
        self._streams.append(stream)
        try:
            await _send_events(response, stream, float(request.query["ping"]))
        except ConnectionResetError:
            pass
        finally:
            self._streams.remove(stream)
        return response


def _patch_vacation(vacation: JSON, patch: JSON) -> JSON:
    """
    Return `vacation` with `patch` applied, or refuse it (RFC 8620, section 5.3).

    Every property is set whole: none has properties of its own for a path to go
    into. `id` may be given only as it is, so that a client can send a whole
    object back. A value of the wrong type is invalidProperties, naming every
    property that had one.
    """
    patched = dict(vacation)
    invalid: list[str] = []
    for name, value in cast("dict[str, object]", patch).items():
        valid = VACATION_PROPERTIES.get(name)
        if valid is None or not valid(value):
            invalid.append(name)
            continue
        # Stalwart keeps a date to the second
        patched[name] = _whole_seconds(value) if name.endswith("Date") else value
    if invalid:
        raise Refused(kind="invalidProperties", properties=invalid)
    return patched


def _whole_seconds(date: object) -> object:
    """Drop the fraction of a second from a UTCDate, as Stalwart does."""
    return re.sub(r"\.\d+Z$", "Z", date) if isinstance(date, str) else date


async def _send_events(
    response: web.StreamResponse,
    stream: _Stream,
    interval: float,
) -> None:
    """Send `stream`'s changes, and a ping after `interval` s of none, until ended."""
    while True:
        try:
            async with asyncio.timeout(interval or None):
                change = await stream.queue.get()
        except TimeoutError:
            ping = json.dumps({"interval": interval})
            await response.write(f"event: ping\ndata: {ping}\n\n".encode())
            continue
        if change is None:
            return
        await response.write(f"event: state\ndata: {change}\n\n".encode())
        if stream.close_after_state:
            return


@asynccontextmanager
async def serve(server: FakeVacationResponseServer) -> AsyncGenerator[str]:
    """Run `server` on 127.0.0.1 and give the URL of its session resource."""
    async with TestServer(server.app(), host="127.0.0.1") as http:
        try:
            yield str(http.make_url("/.well-known/jmap"))
        finally:
            server.hang_up()


@asynccontextmanager
async def connected(
    server: FakeVacationResponseServer,
    *capabilities: type[CapabilityType[JMAPSession, Any, Any]],
) -> AsyncGenerator[JMAPSession]:
    """
    Start a session on `server`, as an application would.

    With the capability alone, unless `capabilities` are given.
    """
    async with (
        serve(server) as endpoint,
        start_session(
            BasicLogin(EMAIL, PASSWORD),
            *(capabilities or (VacationResponseCapability,)),
            jmap_session_endpoint=endpoint,
        ) as session,
    ):
        yield session


def run(
    server: FakeVacationResponseServer,
    scenario: Callable[[JMAPSession], Coroutine[Any, Any, None]],
    *capabilities: type[CapabilityType[JMAPSession, Any, Any]],
) -> None:
    """Run `scenario` in a session on `server`, served for the while."""

    async def main() -> None:
        async with connected(server, *capabilities) as session:
            await scenario(session)

    asyncio.run(main())


async def eventually(condition: Callable[[], bool]) -> None:
    """Wait up to 5 seconds for `condition`, which jmapy's tasks make true."""
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110  # jmapy's state has no event to wait on
            await asyncio.sleep(0.01)


async def pushing(session: JMAPSession) -> None:
    """
    Wait until the server can push changes to `session`.

    The session connects to the event source once something listens, such as
    `session.state_changes`. Await this before staging a change it should hear
    of by a push.
    """
    await eventually(lambda: session.core.push_connected)


# What any JMAP server does (RFC 8620), for the methods above to answer with.


def _only(args: JSON, known: Collection[str]) -> None:
    """Refuse an argument the method doesn't have (RFC 8620, section 3.6.2)."""
    if unknown := set(args) - set(known) - {"accountId"}:
        raise MethodError(
            kind="invalidArguments",
            description=f"Unknown arguments: {sorted(unknown)}",
        )


def _resolve(args: JSON, responses: list[list[object]]) -> JSON:
    """Replace result references ("#ids": {"resultOf": ...}) with their values."""
    resolved: JSON = {}
    for key, value in args.items():  # pyright: ignore[reportAny]
        if not key.startswith("#"):
            resolved[key] = value
            continue
        reference = cast("dict[str, str]", value)
        result = next(
            (
                response
                for name, response, call_id in responses
                if call_id == reference["resultOf"] and name == reference["name"]
            ),
            None,
        )
        if result is None:
            raise MethodError(kind="invalidResultReference")
        resolved[key[1:]] = _pointer(result, reference["path"].split("/")[1:])
    return resolved


def _pointer(value: object, parts: list[str]) -> object:
    """Evaluate a JSON pointer, where * maps over a list (RFC 8620, 3.7)."""
    if not parts:
        return value
    head, *rest = parts
    head = head.replace("~1", "/").replace("~0", "~")
    if head == "*":
        items = [_pointer(item, rest) for item in cast("list[object]", value)]
        # A list from each item is flattened into one
        return [
            leaf
            for item in items
            for leaf in (
                cast("list[object]", item) if isinstance(item, list) else [item]
            )
        ]
    if isinstance(value, list):
        return _pointer(cast("list[object]", value)[int(head)], rest)
    return _pointer(cast("dict[str, object]", value)[head], rest)


# /get


def _get_result(
    found: dict[str, JSON],
    args: JSON,
    *,
    state: int,
    known: Collection[str],
) -> JSON:
    """
    Answer a /get of `found`, by `ids` (all without) and `properties`.

    `known` are the type's properties: asking for another is invalidArguments.
    """
    _only(args, GET_ARGS)
    ids = cast("list[str] | None", args.get("ids"))
    properties = cast("list[str] | None", args.get("properties"))
    if properties is not None and (unknown := set(properties) - set(known)):
        raise MethodError(
            kind="invalidArguments",
            description=f"Unknown properties: {sorted(unknown)}",
        )
    picked = [found[i] for i in (found if ids is None else ids) if i in found]
    return {
        "state": str(state),
        "list": [
            obj
            if properties is None
            else {k: v for k, v in obj.items() if k in {*properties, "id"}}  # pyright: ignore[reportAny]
            for obj in picked
        ],
        "notFound": [i for i in ids or [] if i not in found],
    }


# /set


class Refused(Exception):  # noqa: N818
    """Why a /set refused to create, update or destroy one object (RFC 8620, 5.3)."""

    def __init__(
        self,
        kind: str,
        properties: list[str] | None = None,
        description: str | None = None,
    ) -> None:
        super().__init__(kind)
        self.kind: str = kind
        self.properties: list[str] | None = properties
        self.description: str | None = description

    def response(self) -> JSON:
        answer: JSON = {"type": self.kind}
        if self.properties is not None:
            answer["properties"] = self.properties
        if self.description is not None:
            answer["description"] = self.description
        return answer


@dataclass
class SetOutcome:
    """What a /set did, by object, to answer with."""

    not_created: JSON = field(default_factory=dict[str, Any])
    updated: JSON = field(default_factory=dict[str, Any])
    not_updated: JSON = field(default_factory=dict[str, Any])
    not_destroyed: JSON = field(default_factory=dict[str, Any])


def _begin_set(args: JSON, state: int) -> None:
    """
    Refuse a /set with an unknown argument, or not in the state it expects.

    With `ifInState`, nothing is done unless the type is in that state (RFC 8620,
    section 5.3).
    """
    _only(args, SET_ARGS)
    expected = cast("object", args.get("ifInState"))
    if expected is not None and expected != str(state):
        raise MethodError(kind="stateMismatch")


def _set_result(old_state: int, new_state: int, outcome: SetOutcome) -> JSON:
    """
    Answer a /set, leaving out each map that is empty, as Stalwart does.

    RFC 8620, section 5.3 has them null instead: jmapy reads both.
    """
    answer: JSON = {"oldState": str(old_state), "newState": str(new_state)}
    parts = {
        "updated": outcome.updated,
        "notCreated": outcome.not_created,
        "notUpdated": outcome.not_updated,
        "notDestroyed": outcome.not_destroyed,
    }
    answer.update({name: part for name, part in parts.items() if part})
    return answer
