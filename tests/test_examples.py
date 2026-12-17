# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

"""
The code of the docs, run as it is written.

docs/examples.rst is a sequence: each example uses what those before it made.
Its code blocks are run in that order, in one namespace, in a session on the
fake server, so an example the library no longer fits fails here. Each whole
program of the docs and the README, one that calls asyncio.run, is run too,
logged in to the fake server instead of the one it names. The other blocks are
fragments, and are only compiled.
"""

import ast
import asyncio
import datetime as dt
import inspect
import re
from collections.abc import Callable
from pathlib import Path
from textwrap import dedent
from types import CodeType
from typing import cast

import jmapy.session
import pytest
from jmapy.auth import BasicLogin
from jmapy.session import JMAPSession, start_session

from tests.fakes import (
    CORE_URN,
    EMAIL,
    PASSWORD,
    URN,
    FakeVacationResponseServer,
    pushing,
    run,
    serve,
)

ROOT = Path(__file__).parent.parent
HEADING = re.compile(r"^(.+)\n[=-]{3,}\n", re.MULTILINE)
RST_BLOCK = re.compile(
    r"^\.\. code-block:: python\n\n((?:(?: {3}.*)?\n)+)", re.MULTILINE
)
MARKDOWN_BLOCK = re.compile(r"^```py\n(.*?)^```", re.MULTILINE | re.DOTALL)


def _blocks(text: str, block: re.Pattern[str] = RST_BLOCK) -> list[str]:
    return [dedent(found) for found in cast("list[str]", block.findall(text))]


def _sections(page: Path) -> dict[str, list[str]]:
    """Return the code blocks of `page`, by the heading each is under."""
    parts = HEADING.split(page.read_text())
    return {
        title: _blocks(body)
        for title, body in zip(parts[1::2], parts[2::2], strict=True)
    }


def _compiled(source: str, name: str) -> CodeType:
    code = cast(
        "object", compile(source, name, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    )
    assert isinstance(code, CodeType)
    return code


PAGES = sorted((ROOT / "docs").glob("*.rst"))
EXAMPLES = _sections(ROOT / "docs" / "examples.rst")
FRAGMENTS = {
    f"{page.name}:{number}": source
    for page, pattern in [
        *((page, RST_BLOCK) for page in PAGES),
        (ROOT / "README.md", MARKDOWN_BLOCK),
    ]
    for number, source in enumerate(_blocks(page.read_text(), pattern), 1)
}
PROGRAMS = {
    name: source for name, source in FRAGMENTS.items() if "asyncio.run(" in source
}


class Examples:
    """Runs the examples, one after the other, as one script in a session."""

    def __init__(self, session: JMAPSession) -> None:
        self.names: dict[str, object] = {"session": session}
        self.ran: set[str] = set()

    async def run(self, title: str, *between: Callable[[], object]) -> None:
        """
        Run the blocks of the section `title`, in order.

        After each block but the last, the next of `between` is called: what
        happens on the server before the reader goes on, for the test to stage.
        """
        meanwhile = iter(between)
        for place, source in enumerate(EXAMPLES[title]):
            if place:
                _ = next(meanwhile, lambda: None)()
            code = _compiled(source, f"<{title}>")
            # The value of a block that awaits is a coroutine
            result = cast("object", eval(code, self.names))  # noqa: S307
            if inspect.isawaitable(result):
                await result
        self.ran.add(title)


def test_examples(
    server: FakeVacationResponseServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def scenario(session: JMAPSession) -> None:
        examples = Examples(session)

        # The imports
        await examples.run("Examples")

        await examples.run("See whether the account is replying")
        assert capsys.readouterr().out == "Not replying\n"
        assert examples.names["state"] == "0"

        await examples.run("Turn it on for the holidays")
        assert capsys.readouterr().out == (
            "2026-12-19 17:00:00+00:00 to 2027-01-04 07:00:00+00:00\n"
        )
        assert server.vacation == {
            "id": "singleton",
            "isEnabled": True,
            "fromDate": "2026-12-19T17:00:00Z",
            "toDate": "2027-01-04T07:00:00Z",
            "subject": "Away until 4 January",
            "textBody": "I am away until 4 January, and will answer then.",
            "htmlBody": (
                "<p>I am away until <b>4 January</b>, and will answer then.</p>"
            ),
        }
        # A message in the period is answered, one after it isn't
        server.now = dt.datetime(2026, 12, 24, tzinfo=dt.UTC)
        server.deliver("bob@example.net", "Christmas")
        server.now = dt.datetime(2027, 1, 4, 7, tzinfo=dt.UTC)
        server.deliver("carol@example.net", "New year")
        assert [reply["to"] for reply in server.replies] == ["bob@example.net"]

        await examples.run("Change the message only")
        assert capsys.readouterr().out == "{'singleton': None}\n"
        text = cast("str", server.vacation["textBody"])
        assert text.startswith("I am away until 4 January.")
        assert server.vacation["htmlBody"] is None
        assert server.vacation["subject"] == "Away until 4 January"

        await examples.run("Change it only if nobody else has")
        assert capsys.readouterr().out == (
            "It changed since it was read: read it again\n"
        )
        assert server.vacation["subject"] == "Away until 4 January"

        await examples.run("Read why a change was refused")
        assert capsys.readouterr().out == "singleton invalidProperties ['toDate']\n"
        assert server.vacation["subject"] == "Away until 4 January"

        # As on Stalwart, the change is pushed as one to SieveScript, by another
        # client once the session listens
        server.pushes_as["VacationResponse"] = "SieveScript"

        async def change_on_the_phone() -> None:
            await pushing(session)
            server.change_elsewhere(subject="Back on 4 January")

        phone = asyncio.create_task(change_on_the_phone())
        async with asyncio.timeout(5):
            await examples.run("Hear of a change made elsewhere")
        await phone
        assert capsys.readouterr().out == "Now: Back on 4 January\n"

        await examples.run("Turn it off")
        assert capsys.readouterr().out == "{'singleton': None}\n"
        assert server.vacation["isEnabled"] is False
        assert server.vacation["subject"] == "Back on 4 January"

        # None is left out
        assert examples.ran == set(EXAMPLES)

    run(server, scenario)


def test_programs(
    server: FakeVacationResponseServer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def main() -> None:
        async with serve(server) as endpoint:

            def on_the_fake(_login: object, *capabilities: object, **options: object):  # noqa: ANN202  # pyright: ignore[reportUnknownParameterType]
                """Start the session a program asks for, on the fake server."""
                options["jmap_session_endpoint"] = endpoint
                return start_session(  # pyright: ignore[reportUnknownVariableType]
                    BasicLogin(EMAIL, PASSWORD),
                    *capabilities,  # pyright: ignore[reportArgumentType]
                    **options,  # pyright: ignore[reportArgumentType]
                )

            # A program imports start_session when it runs, and so gets this one
            monkeypatch.setattr(jmapy.session, "start_session", on_the_fake)
            for name, source in PROGRAMS.items():
                code = _compiled(source, name)
                # It calls asyncio.run itself, so it has a thread of its own
                await asyncio.to_thread(exec, code, {"__name__": "__main__"})

    asyncio.run(main())
    # The program that opens docs/usage.rst reads it on a new account, then the
    # README's turns it on
    assert list(PROGRAMS) == ["usage.rst:1", "README.md:1"]
    assert capsys.readouterr().out.splitlines() == [
        "Not replying",
        "Replying from 2026-12-19 17:00:00+00:00 to 2027-01-04 07:00:00+00:00",
    ]
    assert server.vacation["subject"] == "Away until 4 January"
    assert [request["using"] for request in server.api_requests] == [
        [CORE_URN, URN],
    ] * len(PROGRAMS)


def test_every_block_compiles() -> None:
    for name, source in FRAGMENTS.items():
        assert _compiled(source, name)


def test_the_blocks_are_found() -> None:
    # Markup this file can't read fails here, instead of leaving code untested
    assert len(EXAMPLES) == 8
    assert all(EXAMPLES.values())
    assert sum(name.startswith("usage.rst") for name in FRAGMENTS) == 7
    assert sum(name.startswith("index.rst") for name in FRAGMENTS) == 1
    assert sum(name.startswith("README.md") for name in FRAGMENTS) == 1
