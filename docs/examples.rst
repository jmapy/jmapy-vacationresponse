Examples
========

Each example runs in a session started as in :doc:`usage`, with these imports:

.. code-block:: python

   import datetime as dt

   from jmapy.errors import JMAPYMethodError

   from jmapy.capability.vacationresponse import VacationResponse

See whether the account is replying
-----------------------------------

.. code-block:: python

   response = await session.execute(
       VacationResponse.get()
   )
   answer = response.expect_first()
   (vacation,) = answer.list
   state = answer.state
   if vacation.is_enabled:
       print("Replying, until", vacation.to_date or "turned off")
   else:
       print("Not replying")

Without ids, ``VacationResponse.get`` fetches the account's one vacation
response. A new account's is off, with nothing else set. The state is kept for
`Change it only if nobody else has`_.

Turn it on for the holidays
---------------------------

.. code-block:: python

   cet = dt.timezone(dt.timedelta(hours=1), "CET")
   response = await session.execute(
       VacationResponse.set(
           update={
               VacationResponse.SINGLETON: {
                   VacationResponse.is_enabled: True,
                   VacationResponse.from_date: dt.datetime(2026, 12, 19, 18, tzinfo=cet),
                   VacationResponse.to_date: dt.datetime(2027, 1, 4, 8, tzinfo=cet),
                   VacationResponse.subject: "Away until 4 January",
                   VacationResponse.text_body: (
                       "I am away until 4 January, and will answer then."
                   ),
                   VacationResponse.html_body: (
                       "<p>I am away until <b>4 January</b>, and will answer then.</p>"
                   )
               }
           }
       ).then(
           lambda _: VacationResponse.get()
       )
   )
   changed, got = response.expect_all()
   (vacation,) = got.list
   print(vacation.from_date, "to", vacation.to_date)

The replies start at six on Friday evening, and stop at eight on the Monday
morning, in the user's time zone. The dates are sent in UTC, and come back in
UTC: the same moments. A message that arrives from the first moment, and before
the second, is answered with the subject and the message, in plain text and in
HTML, for the mail program at the other end to choose.

Change the message only
-----------------------

.. code-block:: python

   response = await session.execute(
       VacationResponse.set(
           update={
               VacationResponse.SINGLETON: {
                   VacationResponse.text_body: (
                       "I am away until 4 January. For anything urgent, "
                       "write to help@example.com."
                   ),
                   VacationResponse.html_body: None
               }
           }
       )
   )
   print(response.expect_first().updated)

A patch changes what it names and nothing else, so the dates and the subject
stay as they were. With ``html_body`` None, the replies have the text alone, or
HTML the server makes from it: an HTML body left as it was would say something
else.

Change it only if nobody else has
---------------------------------

.. code-block:: python

   try:
       response = await session.execute(
           VacationResponse.set(
               update={
                   VacationResponse.SINGLETON: {
                       VacationResponse.subject: "Out of the office"
                   }
               },
               if_in_state=state
           )
       )
       state = response.expect_first().new_state
   except JMAPYMethodError as error:
       if error.type != "stateMismatch":
           raise
       print("It changed since it was read: read it again")

``state`` is the state of the first example, and the vacation response has been
changed twice since, so the server refuses the call and changes nothing. A
program that shows the vacation response, then saves what its user edited, does
this so as not to undo a change made meanwhile on another device.

Read why a change was refused
-----------------------------

.. code-block:: python

   response = await session.execute(
       VacationResponse.set(
           update={
               VacationResponse.SINGLETON: {
                   VacationResponse.subject: "Away",
                   VacationResponse.to_date: "after the holidays"
               }
           }
       )
   )
   for object_id, error in (response.expect_first().not_updated or {}).items():
       print(object_id, error.type, error.properties)

A refused change doesn't raise. The SetError says why, here
``invalidProperties``, and which properties were at fault: ``toDate``, which
must be a date. None of the patch is applied, so the subject is unchanged too.

Hear of a change made elsewhere
-------------------------------

.. code-block:: python

   async with session.state_changes(VacationResponse, "SieveScript") as changes:
       async for change in changes:
           response = await session.execute(
               VacationResponse.get()
           )
           (vacation,) = response.expect_first().list
           print("Now:", vacation.subject)
           break

The server pushes the new state of the vacation response when it changes, here
from another device, and the program fetches it again, as there is nothing to
fetch only the changes with. Stalwart pushes the change as one to
``SieveScript``, which is why both are listened for. A program that keeps
listening leaves out the ``break``.

Turn it off
-----------

.. code-block:: python

   response = await session.execute(
       VacationResponse.set(
           update={
               VacationResponse.SINGLETON: {
                   VacationResponse.is_enabled: False
               }
           }
       )
   )
   print(response.expect_first().updated)

The rest stays as it was, ready for next time. Turning it off is how to stop
the replies early: the dates only matter while it is on.
