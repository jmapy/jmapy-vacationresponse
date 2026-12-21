jmapy-vacationresponse
======================

The JMAP Vacation Response capability (RFC 8621, section 8) for `jmapy
<https://jmapy.github.io/jmapy/>`_, the asyncio JMAP client. It adds one data
type, `.VacationResponse`: the automatic reply to the mail that arrives while
the user is away, with its methods and model, typed like the rest of jmapy.

.. code-block:: python

   async with start_session(
       login,
       VacationResponseCapability
   ) as session:
       response = await session.execute(
           VacationResponse.set(
               update={
                   VacationResponse.SINGLETON: {
                       VacationResponse.is_enabled: True,
                       VacationResponse.subject: "Away until Monday"
                   }
               }
           )
       )

That turns the account's automatic reply on, with a subject of its own, from
now until it is turned off. Its message is the one it had, or one the server
writes.

Install
-------

.. code-block:: console

   $ pip install jmapy-vacationresponse

This installs jmapy too, and ``uv add jmapy-vacationresponse`` works the same. It needs
Python 3.12 or later, and installs as ``jmapy.capability.vacationresponse``.

.. toctree::
   :maxdepth: 2

   usage
   examples
   api

.. toctree::
   :caption: Other jmapy packages

   jmapy <https://jmapy.github.io/jmapy/>
   jmapy-mail <https://jmapy.github.io/jmapy-mail/>
   jmapy-submission <https://jmapy.github.io/jmapy-submission/>
   jmapy-mdn <https://jmapy.github.io/jmapy-mdn/>
   jmapy-quota <https://jmapy.github.io/jmapy-quota/>
   jmapy-contacts <https://jmapy.github.io/jmapy-contacts/>
   jmapy-sieve <https://jmapy.github.io/jmapy-sieve/>
   jmapy-stalwart <https://jmapy.github.io/jmapy-stalwart/>
