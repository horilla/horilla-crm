"""Celery tasks for the reports app."""

# Standard library imports
import logging

# Third-party imports (Django)
from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def take_historical_snapshots():
    """Daily: store the tracked values of every record, then thin old rows."""
    from horilla.contrib.reports.models import HistoricalSnapshot, HistoricalTrendModel

    written = HistoricalTrendModel.take_snapshots()
    pruned = HistoricalSnapshot.prune()
    logger.info("Historical snapshots written: %s, pruned: %s", written, pruned)
    return f"Wrote {sum(written.values())} snapshot rows, pruned {pruned}"
