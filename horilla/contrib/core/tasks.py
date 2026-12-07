"""Celery tasks for the Core app.

This module provides:
- Periodic exchange-rate refresh
- Background event listeners

Scheduled exports (processing, file building and delivery) live in
``horilla.contrib.mail``.
"""

# Standard library imports
import logging
from datetime import timedelta

# Third-party imports
from celery import shared_task

# First party imports (Horilla)
from horilla.utils import timezone
from horilla.utils.translation import gettext as _

logger = logging.getLogger(__name__)


@shared_task
def refresh_exchange_rates():
    """
    Refresh currency rates for companies that keep rates up to date and whose
    chosen frequency (daily or weekly) has elapsed.
    """
    from .models import Company
    from .services.exchange_rates import refresh_company_rates

    now = timezone.now()
    for company in Company.objects.filter(
        activate_multiple_currencies=True,
        auto_fetch_exchange_rate=True,
        auto_update_rates=True,
    ):
        interval = timedelta(
            days=7 if company.rate_refresh_frequency == "weekly" else 1
        )
        last = company.rates_last_refreshed
        if last and now - last < interval - timedelta(minutes=5):
            continue
        try:
            refresh_company_rates(company)
        except Exception:
            logger.exception("Exchange rate refresh failed for company %s", company.pk)


@shared_task(name="horilla.core.run_event_listener")
def run_event_listener(listener_path, event_name, payload_json):
    """
    Run one event listener in the background.

    Queued by ``events.emit`` for listeners registered with ``background=True``.
    The payload arrives as JSON, so dates are ISO text.
    """
    import importlib
    import json

    module_path, _, function_name = listener_path.rpartition(".")
    function = getattr(importlib.import_module(module_path), function_name)
    return function(json.loads(payload_json))
