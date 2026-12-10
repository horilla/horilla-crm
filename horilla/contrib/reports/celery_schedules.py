"""Celery beat schedule for the reports app."""

from celery.schedules import crontab

HORILLA_BEAT_SCHEDULE = {
    "take-historical-snapshots-daily": {
        "task": "horilla.contrib.reports.tasks.take_historical_snapshots",
        "schedule": crontab(hour=1, minute=0),
    },
}
