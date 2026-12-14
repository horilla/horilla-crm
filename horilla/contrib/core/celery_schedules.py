"""
Celery beat schedules for the Horilla Core app.

Defines periodic tasks used by the core system,
such as refreshing exchange rates.
"""

# Standard library imports
from datetime import timedelta

HORILLA_BEAT_SCHEDULE = {
    "refresh-exchange-rates": {
        "task": "horilla.contrib.core.tasks.refresh_exchange_rates",
        "schedule": timedelta(hours=1),
    },
}
