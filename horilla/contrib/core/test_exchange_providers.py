"""
Tests for the built-in exchange rate providers that are only used when picked.
"""

# Standard library imports
from decimal import Decimal
from unittest import mock

# Third-party imports (Django)
from django.test import SimpleTestCase

# Local imports
from .services import exchange_providers


class AllRatesTodayProviderTests(SimpleTestCase):
    """The ``allratestoday`` source: selectable, outside the automatic chain."""

    def test_listed_as_a_source_but_not_in_automatic(self):
        choices = dict(exchange_providers.get_provider_choices())
        self.assertIn("allratestoday", choices)
        self.assertNotIn("AllRatesToday", choices[exchange_providers.AUTO_KEY])

    def test_fetch_returns_requested_rates(self):
        payload = {
            "amount": 1,
            "base": "USD",
            "date": "2026-12-11",
            "rates": {"EUR": 0.92421442, "GBP": 0.77176525},
        }
        with mock.patch.object(
            exchange_providers, "fetch_json", return_value=payload
        ) as fetch:
            rates, label = exchange_providers.fetch_rates(
                "USD", ["EUR", "GBP"], "allratestoday"
            )
        fetch.assert_called_once_with(
            "https://allratestoday.com/api/compat/frankfurter/latest",
            params={"from": "USD", "to": "EUR,GBP"},
        )
        self.assertEqual(rates, {"EUR": Decimal("0.9242"), "GBP": Decimal("0.7718")})
        self.assertEqual(label, "AllRatesToday (ECB)")

    def test_fetch_failure_returns_nothing(self):
        with mock.patch.object(exchange_providers, "fetch_json", return_value=None):
            rates, label = exchange_providers.fetch_rates(
                "NGN", ["EUR"], "allratestoday"
            )
        self.assertEqual(rates, {})
        self.assertIsNone(label)
