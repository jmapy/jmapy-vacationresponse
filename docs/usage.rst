Using it with jmapy
===================

jmapy-vacationresponse adds only its own data type. The rest is jmapy's:
logins, sessions, method chains and result references, and push. If you are new
to jmapy, its `quickstart <https://jmapy.github.io/jmapy/guide/quickstart.html>`_
explains those. This page covers what jmapy-vacationresponse adds.

Starting a session
------------------

Pass `.VacationResponseCapability` to ``start_session``. A request about the
vacation response then names the capability in its ``using`` by itself. It
needs no other capability.

.. code-block:: python

   import asyncio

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
               VacationResponse.get()
           )
           (vacation,) = response.expect_first().list
           print("Replying" if vacation.is_enabled else "Not replying")


   asyncio.run(main())

The capability has no settings: RFC 8621 (section 1.3.3) makes both of its
objects in the session resource empty. ``session.supports(VacationResponseCapability)``
says whether the server has it. An account has a vacation response only if the
capability is in its ``accountCapabilities``: a shared account may have mail
and no vacation response (section 1.4).

.. code-block:: python

   from jmapy.capability.vacationresponse import VacationResponseCapability

   for account_id, account in session.accounts.items():
       if VacationResponseCapability.URN in account.account_capabilities:
           print(account.name, "has a vacation response")

The data type
-------------

The one data type is a class with a class method for each of its JMAP methods:

.. list-table::
   :header-rows: 1

   * - Type
     - Methods
   * - `.VacationResponse`
     - ``get``; ``set``, with ``update`` only

A method returns a method chain, which ``.then`` adds calls to and
``session.execute`` sends, as for any jmapy type. The properties are class
attributes in snake_case, such as ``VacationResponse.is_enabled`` and
``VacationResponse.text_body``.

An account has exactly one vacation response, and its id is always
``"singleton"``, which is also ``VacationResponse.SINGLETON`` (section 8.1). So
``VacationResponse.set`` has no ``create`` and no ``destroy``: the server would
refuse both, with the SetError ``singleton``. There is no ``changes`` and no
``query`` either, as the RFC defines neither.

Reading the vacation response
-----------------------------

A `.VacationResponse` has these properties (section 8):

- ``is_enabled``: whether the server replies to the messages that arrive
  between the dates.
- ``from_date``: when the replies start, a datetime in UTC. None means at once.
- ``to_date``: when they stop. A message is answered if it arrives before then.
  None means never.
- ``subject``: the subject of the replies. None lets the server choose one.
- ``text_body`` and ``html_body``: the message, in plain text and in HTML. When
  one is None, the server may make it from the other, or send the other alone.
  When both are None, the server writes a message.

.. code-block:: python

   response = await session.execute(
       VacationResponse.get()
   )
   (vacation,) = response.expect_first().list
   if vacation.is_enabled:
       print(
           "From",
           vacation.from_date or "now",
           "to",
           vacation.to_date or "further notice"
       )
       print(vacation.subject, vacation.text_body)

``VacationResponse.get()`` without ids fetches the one there is.
``VacationResponse.get(properties=[...])`` fetches only those properties, and
the id. Of the others, those that may be None read None, and ``is_enabled``
raises ``TypeError``.

The server keeps the rules for automatic replies in RFC 3834: it doesn't answer
a message that was itself sent automatically, or a mailing list's, and answers
each sender once in a while rather than every time. How often is the server's
choice, and the RFC gives no property for it.

Changing it
-----------

``VacationResponse.set(update={...})`` changes the vacation response by a
patch: a mapping from the id, ``"singleton"``, to the properties to change and
their new values. It changes those properties and no others (RFC 8620, section
5.3). A property is named by its class attribute, as here, or by its JMAP name
as a string, ``"isEnabled"``.

.. code-block:: python

   import datetime as dt

   response = await session.execute(
       VacationResponse.set(
           update={
               VacationResponse.SINGLETON: {
                   VacationResponse.is_enabled: True,
                   VacationResponse.from_date: dt.datetime(
                       2026, 12, 19, 17, tzinfo=dt.UTC
                   ),
                   VacationResponse.to_date: None,
                   VacationResponse.subject: "Away"
               }
           }
       )
   )
   changed = response.expect_first()
   print(changed.updated)

A date may be in any time zone: it is sent as the same moment in UTC, as a
JMAP ``UTCDate`` must be (RFC 8620, section 1.4). A naive datetime, without a
time zone, raises ``ValueError`` before anything is sent. None, as for
``to_date`` here, leaves that end of the period open.

The answer's ``updated`` is ``{"singleton": None}`` when the change was made:
the server changed nothing that the patch didn't say. A change it refused is in
``not_updated`` instead, with the reason, and doesn't raise.

To send back an object as it was read, with some properties changed, patch it
with all of them: the server takes ``id`` as long as it is unchanged.

.. code-block:: python

   (vacation,) = response.expect_first().list
   response = await session.execute(
       VacationResponse.set(
           update={
               vacation.id: {**vacation.to_dict(), "subject": "Back soon"}
           }
       )
   )

When the server refuses
-----------------------

RFC 8621 adds no errors of its own. The vacation response is refused with RFC
8620's SetErrors, in the ``not_updated`` (or ``not_created`` and
``not_destroyed``) of the answer:

.. list-table::
   :header-rows: 1

   * - SetError
     - When
   * - ``singleton``
     - A create or a destroy, which ``VacationResponse.set`` doesn't send: there
       is exactly one vacation response.
   * - ``notFound``
     - An update of an id other than ``"singleton"``.
   * - ``invalidProperties``
     - An update that changes ``id``, gives a property a value of the wrong
       type, such as None for ``is_enabled``, or names a property there isn't.
       ``properties`` lists the ones at fault, and none of the patch is
       applied.

.. code-block:: python

   response = await session.execute(
       VacationResponse.set(
           update={
               VacationResponse.SINGLETON: {
                   VacationResponse.subject: "Away"
               }
           }
       )
   )
   refused = response.expect_first().not_updated or {}
   if "singleton" in refused:
       print(refused["singleton"].type, refused["singleton"].properties)

A whole call fails with one of the errors of the standard methods, which
``expect_first`` and ``expect_all`` raise as ``JMAPYMethodError``:
``stateMismatch`` from ``set``, when its ``if_in_state`` isn't the state the
vacation response is in, and ``accountNotSupportedByMethod`` from either
method, for an account without the capability.

Keeping up with changes
-----------------------

The vacation response has a state, which ``get`` gives as ``state`` and
``set`` as ``new_state``. ``VacationResponse.set(update=..., if_in_state=state)``
changes it only if it is still in that state: if another client changed it
since, the call fails with ``stateMismatch`` and changes nothing.

There is no ``VacationResponse.changes``: with one object, fetching it again is
how to see what changed. ``session.state_changes(VacationResponse)`` tells when
to, as the server pushes its new state at each change (RFC 8621, section 1.5).
jmapy's guide to `push <https://jmapy.github.io/jmapy/guide/push.html>`_ has the
details. For the same reason, a vacation response can't be kept in a
repository: ``session.add_repo`` needs ``changes``.

.. code-block:: python

   async with session.state_changes(VacationResponse, "SieveScript") as changes:
       async for change in changes:
           response = await session.execute(
               VacationResponse.get()
           )
           (vacation,) = response.expect_first().list
           print("Now", "on" if vacation.is_enabled else "off")

``"SieveScript"`` is there for Stalwart, which pushes the changes as those of
Sieve scripts (see below). On a server that pushes them as the RFC says, it
only makes the program fetch the vacation response again when a Sieve script
changes.

On Stalwart
-----------

jmapy-vacationresponse was run against Stalwart 0.16.27 and 1.3.0, which agree
with each other, and with the RFC in what a client sends and reads. They differ
from the RFC in these ways:

- **A change is pushed as one to** ``SieveScript``, never to
  ``VacationResponse``. Stalwart keeps the vacation response as a Sieve script,
  named ``vacation`` on 0.16 and ``managed`` on 1.3, and the pushed state is the
  one ``VacationResponse.set`` answered with. Listen for both, as above.
- **It accepts more than the RFC allows**: None for ``is_enabled``, which it
  keeps as False, a date at another offset than UTC, which it converts, and a
  name in ``properties`` that isn't a property, which it ignores. The library
  sends none of these.
- **It keeps dates to the second.** A fraction of a second is dropped, so a
  datetime with microseconds reads back without them.
- **A destroy of any id** is refused with ``singleton``, not only one of
  ``"singleton"``.
- **What it writes for you**: a reply without a ``subject`` has ``Auto:`` and
  the subject of the message it answers, and one without a body says "I am
  away." Each carries ``Auto-Submitted: auto-replied``, as RFC 3834 asks.
