"""How a lead reads in pickers and links, and the hook that changes it."""

from unittest import mock

from django.test import SimpleTestCase

from horilla_crm.leads.models import Lead


class LeadDisplayNameTests(SimpleTestCase):
    """str(lead) goes through get_display_name()."""

    def test_title_and_id(self):
        """A lead with a title and pk renders as title-pk."""
        self.assertEqual(str(Lead(title="Acme", pk=17)), "Acme-17")

    def test_str_follows_get_display_name(self):
        """A patched get_display_name is what str() returns."""
        with mock.patch.object(Lead, "get_display_name", return_value="custom"):
            self.assertEqual(str(Lead(title="Acme", pk=17)), "custom")
