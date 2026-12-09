"""
Support for the lead tests that save leads and need ``transaction.on_commit()``.

The assignment-rule engine runs from ``Lead``'s ``post_save`` signal through
``transaction.on_commit()``. ``TestCase`` runs every test inside a transaction
that it rolls back, so Django keeps those callbacks until the end of the test
and then drops them. ``captureOnCommitCallbacks(execute=True)`` runs them, but
only when its block ends, which is later than the server would run them.

The server runs requests in autocommit mode (``ATOMIC_REQUESTS`` is off), where
a callback runs at once when no atomic block is open, and otherwise when the
outermost atomic block commits. That moment is what the tests have to see: run
too early, the engine reads a lead whose custom field values
``form.save_m2m()`` has not written yet. ``autocommit_on_commit()`` gives a
``TestCase`` the same moment, so these tests do not need a
``TransactionTestCase``, which empties every table and runs the post-migrate
seeding again after each test.
"""

# Standard library imports
import logging
from contextlib import contextmanager
from unittest import mock

# Third-party imports (Django)
from django.db import DEFAULT_DB_ALIAS, connections, transaction

logger = logging.getLogger(__name__)


def _run_callback(func, robust):
    """Run one on_commit callback the way Django does after a commit."""
    if not robust:
        func()
        return
    try:
        func()
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.error(
            "Error calling %s in on_commit() (%s).",
            getattr(func, "__qualname__", func),
            exc,
            exc_info=True,
        )


@contextmanager
def autocommit_on_commit(using=DEFAULT_DB_ALIAS):
    """
    Inside a ``TestCase``, run on_commit callbacks when autocommit would.

    While the block runs, a callback registered outside every atomic block
    the code under test opened runs at once. One registered inside such a
    block runs when the outermost of them exits without error, and is dropped
    with the savepoint when it rolls back. The ``TestCase``'s own transaction
    does not count: the blocks already open when this one starts are the
    test's.
    """
    connection = connections[using]
    # Atomic blocks open at the start belong to TestCase. Callbacks registered
    # before this block stay where they are: they are not ours to run.
    test_depth = len(connection.atomic_blocks)
    start = len(connection.run_on_commit)
    real_on_commit = connection.on_commit
    real_exit = transaction.Atomic.__exit__

    def run_pending():
        """What a COMMIT does: run the callbacks it was holding, in order."""
        while len(connection.run_on_commit) > start:
            _savepoints, func, robust = connection.run_on_commit.pop(start)
            _run_callback(func, robust)

    def on_commit(func, robust=False):
        """Stand-in for ``connection.on_commit`` while the block runs."""
        if len(connection.atomic_blocks) > test_depth:
            real_on_commit(func, robust)  # held until the code's block exits
        else:
            _run_callback(func, robust)  # autocommit: nothing to wait for

    def atomic_exit(atomic, exc_type, exc_value, traceback):
        """``Atomic.__exit__``, then the commit's callbacks if it was the outermost."""
        result = real_exit(atomic, exc_type, exc_value, traceback)
        # Back at the test's own depth: the code's outermost block is over.
        # A rollback has already removed the callbacks registered inside it.
        if (
            connections[atomic.using or DEFAULT_DB_ALIAS] is connection
            and len(connection.atomic_blocks) == test_depth
        ):
            run_pending()
        return result

    with mock.patch.object(connection, "on_commit", on_commit), mock.patch.object(
        transaction.Atomic, "__exit__", atomic_exit
    ):
        yield


class AutocommitOnCommitMixin:
    """Give every test of a ``TestCase`` the on_commit timing of the server."""

    def setUp(self):
        """Run on_commit callbacks as autocommit would, from here to the end of the test."""
        self.enterContext(autocommit_on_commit())
        super().setUp()
