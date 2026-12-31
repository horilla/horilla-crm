"""
Lead integration tests for custom fields in the List Fields modal.

Custom fields belong to the core platform, which must not depend on
``horilla_crm``, so these tests, which need a model with custom fields and a
list, live in the Lead app.
"""

# Third-party imports (Django)
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.test import TestCase
from login_history.models import post_login, post_logout

# First party imports (Horilla)
from horilla.auth.models import User
from horilla.contrib.core.models import (
    Company,
    HorillaContentType,
    ListColumnVisibility,
)
from horilla.contrib.field_management.models import CustomFieldDefinition
from horilla.urls import reverse
from horilla_crm.leads.models import Lead


class CustomFieldColumnSelectorTests(TestCase):
    """The modal opens and saves for a list whose model has a custom field."""

    @classmethod
    def setUpClass(cls):
        """Disconnect the login/logout signals so the test client can log in without a user agent."""
        super().setUpClass()
        # django-login-history reads request.META['HTTP_USER_AGENT'] on
        # login/logout, which the test client's bare request doesn't set.
        user_logged_in.disconnect(post_login)
        user_logged_out.disconnect(post_logout)

    @classmethod
    def tearDownClass(cls):
        """Reconnect the login/logout signals so other tests are not affected."""
        user_logged_in.connect(post_login)
        user_logged_out.connect(post_logout)
        super().tearDownClass()

    def setUp(self):
        """Create a company, a superuser and a custom field on Lead."""
        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.user = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.company,
        )
        definition = CustomFieldDefinition.objects.create(
            name="Region",
            field_type="small_text",
            content_type=HorillaContentType.objects.get_for_model(Lead),
            company=self.company,
        )
        self.key = f"cf_{definition.pk}"
        self.client.force_login(self.user)
        self.url = reverse("generics:column_selector")
        self.params = {
            "app_label": "leads",
            "model_name": "Lead",
            "url_name": "leads_list",
        }

    def open_selector(self):
        """GET the modal and return its response."""
        response = self.client.get(self.url, self.params, HTTP_HX_REQUEST="true")
        self.assertEqual(response.status_code, 200)
        return response

    def save_columns(self, names):
        """Save ``names`` as the list's columns, in that order."""
        response = self.client.post(
            self.url, {**self.params, "visible_fields": names}, HTTP_HX_REQUEST="true"
        )
        self.assertEqual(response.status_code, 200)

    def test_opens_with_the_custom_field_available(self):
        """A custom field that isn't a column yet is offered in Available Fields."""
        response = self.open_selector()
        available = [row[1] for row in response.context["available_fields"]]
        self.assertEqual(available.count(self.key), 1)
        self.assertContains(response, "Region")

    def test_opens_with_the_custom_field_as_a_column(self):
        """A saved custom field column keeps its place among the visible fields."""
        self.save_columns(["title", self.key, "lead_status"])
        response = self.open_selector()
        visible = [row[1] for row in response.context["visible_fields"]]
        available = [row[1] for row in response.context["available_fields"]]
        self.assertEqual(visible, ["title", self.key, "lead_status"])
        self.assertNotIn(self.key, available)

    def test_saved_columns_stay_label_and_name(self):
        """The modal's icon and slot values are never stored with the columns."""
        self.save_columns(["title", self.key])
        visibility = ListColumnVisibility.all_objects.get(
            user=self.user, model_name="Lead", url_name="leads_list"
        )
        self.assertIn(["Region", self.key], visibility.visible_fields)
        self.assertEqual({len(row) for row in visibility.visible_fields}, {2})
