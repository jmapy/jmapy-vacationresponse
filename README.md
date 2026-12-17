# jmapy-vacationresponse

The JMAP Vacation Response capability (RFC 8621, section 8) for
[jmapy](https://github.com/jmapy/jmapy), the asyncio JMAP client. Pass
`VacationResponseCapability` to `start_session`, and a session's requests can
read and change an account's automatic reply to the mail that arrives while
its user is away, with the `VacationResponse` data type:

 - Both methods of RFC 8621's vacation response: `VacationResponse/get` and
   `/set`. An account has exactly one, whose id is `"singleton"`, so
   `VacationResponse.set` takes only an `update`: the server refuses to create
   another or to destroy that one.
 - Changes as patches of typed properties, such as `VacationResponse.subject`,
   and dates as datetimes in any time zone, sent in UTC as the RFC requires and
   read back as aware datetimes. None leaves either end of the period open.
 - Telling when it changes elsewhere, with `session.state_changes`. Stalwart
   pushes those changes as `SieveScript`'s, and the documentation says how to
   hear them there too.

It installs under the `jmapy.capability` namespace, as
`jmapy.capability.vacationresponse`.

## Quick Example

```py
import asyncio
import datetime as dt

from jmapy.auth import BasicLogin
from jmapy.session import start_session

from jmapy.capability.vacationresponse import (
    VacationResponse,
    VacationResponseCapability
)


async def main() -> None:
    login = BasicLogin("me@example.com", "secret")
    async with start_session(
        login,
        VacationResponseCapability
    ) as session:
        response = await session.execute(
            VacationResponse.set(
                update={
                    VacationResponse.SINGLETON: {
                        VacationResponse.is_enabled: True,
                        VacationResponse.from_date: dt.datetime(
                            2026, 12, 19, 17, tzinfo=dt.UTC
                        ),
                        VacationResponse.to_date: dt.datetime(
                            2027, 1, 4, 7, tzinfo=dt.UTC
                        ),
                        VacationResponse.subject: "Away until 4 January",
                        VacationResponse.text_body: "I am away, and will reply then."
                    }
                }
            ).then(
                lambda _: VacationResponse.get()
            )
        )
        changed, got = response.expect_all()
        if changed.not_updated:
            print("Refused:", changed.not_updated["singleton"].type)
        (vacation,) = got.list
        print(
            "Replying" if vacation.is_enabled else "Not replying",
            "from",
            vacation.from_date,
            "to",
            vacation.to_date
        )


asyncio.run(main())
```

It turns on the account's out-of-office reply for the holidays, and reads it
back in the same request. The `set` patches the account's one
`VacationResponse`, `"singleton"`: it changes the properties the patch names and
no others. While it is enabled, the server answers each message that arrives on
or after `from_date` and before `to_date` with the subject and the body,
following the rules of RFC 3834, which keep it from answering mailing lists or
the same sender over and over. Without a subject or a body, the server writes
its own. A refused change doesn't raise: it is in `not_updated`, with the
reason, such as `invalidProperties` for a value of the wrong type.
jmapy's [documentation](https://jmapy.github.io/jmapy/) explains sessions,
logins and requests.

## Installation

```sh
pip install jmapy-vacationresponse
```

This installs jmapy too. jmapy-vacationresponse needs Python 3.12 or later. It is pure
Python, so the same wheel installs on every platform.

## Documentation

The documentation is at <https://jmapy.github.io/jmapy-vacationresponse/>: how to use it with
jmapy, examples of common operations, and the API reference.

## License

jmapy-vacationresponse is released under the
[MIT License](https://github.com/jmapy/jmapy-vacationresponse/blob/main/LICENSE).
Copyright (c) 2026 Nathan Zilora.

## Contributing

Bug reports and pull requests are welcome: open an
[issue](https://github.com/jmapy/jmapy-vacationresponse/issues) or a
[pull request](https://github.com/jmapy/jmapy-vacationresponse/pulls) on GitHub. A pull
request needs CI to pass, which includes every test at 100% line and branch
coverage, so a change comes with tests for what it adds.

### Setting up

The easiest way is the Nix flake, which takes Python from nixpkgs at the
version in `.python-version` and builds every dependency from `uv.lock`. With
direnv, run `direnv allow` once; without it, use `nix develop`. The dev shell
provides Python, uv and nixfmt, runs `uv sync` if there is no `.venv` yet, and
points git at `.githooks`. Its pre-commit hook runs `nix fmt`, the ruff,
basedpyright and docs checks and the tests, and stages the fixes.

```sh
nix flake check   # sandboxed: every test with 100% coverage, ruff, basedpyright, the docs
nix fmt           # ruff's safe fixes and formatting, nixfmt
nix build         # Python with the library installed, in ./result
nix build .#dist  # the wheel and sdist, in ./result
nix flake update  # upgrade the flake inputs; `uv sync --upgrade` for Python packages
```

Nix only sees files tracked by git, so `git add` new files before running these.

Without Nix, uv is enough: `uv sync` installs the dependencies from `uv.lock`.

```sh
uv run pytest --cov     # the tests, in parallel, with the coverage report
uv run ruff check .     # lint, and `uv run ruff format .` to format
uv run basedpyright     # type-check
uv run --group docs sphinx-build -W docs docs/_build   # the docs
```

The tests never reach a real server. `tests/fakes.py` has an in-memory JMAP
server with an account's one vacation response, which answers
`VacationResponse/get` and `/set` as RFC 8621 and RFC 8620 define them, sends
the replies that the rule of section 8 calls for when a test delivers mail, and
follows Stalwart 0.16 and 1.3 where the RFCs leave a choice.
The scenario tests in `tests/test_scenarios.py` run it on 127.0.0.1 and drive
it through a real jmapy session, so the requests go over HTTP and their answers
come back through this library's models. The other test files check the
arguments each method sends and the models that read the answers.
`uv run pytest -n0` runs them in one process, for a debugger.

### CI and releases

GitHub Actions runs `.github/workflows/ci.yml` for every pull request and every
push. It runs Build (`build.yml`), which makes the sdist and the wheel, then
Test (`test.yml`), which runs ruff, basedpyright and every test at 100%
coverage, builds the docs, and installs the wheel on its own under each
supported Python to run the suite against it. jmapy-vacationresponse is pure Python, so the
one wheel is for every platform. A push to `main` also deploys the docs to
GitHub Pages.

To release, bump `version` in `pyproject.toml`, merge it to `main`, and push a
tag of the same version, such as `1.0.1`, on that commit. CI then builds and
tests it again, checks that the tag is the version and is on `main`, and
publishes the sdist and the wheel to PyPI through trusted publishing.
