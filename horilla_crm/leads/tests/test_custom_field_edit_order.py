"""
Lead integration tests for the place of custom fields in Edit Details.

Custom fields belong to the core platform, which must not depend on
``horilla_crm``, so these tests, which need a model with custom fields and a
detail page, live in the Lead app.
"""

# Standard library imports
import re
from unittest import skipUnless

# Third-party imports (Django)
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.test import TestCase
from login_history.models import post_login, post_logout

# First party imports (Horilla)
from horilla.apps import apps
from horilla.auth.models import User
from horilla.contrib.core.models import (
    Company,
    DetailFieldVisibility,
    HorillaContentType,
)
from horilla.contrib.field_management.models import (
    CustomFieldDefinition,
    CustomFieldValue,
)
from horilla.urls import reverse
from horilla_crm.leads.models import Lead, LeadStatus


class CustomFieldEditOrderTests(TestCase):
    """Edit Details shows the same fields as the Details tab, in the same order."""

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
        """Create a lead with two custom fields and a superuser who sees it."""
        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.user = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.company,
        )
        status = LeadStatus.objects.create(
            name="New", probability=10, company=self.company
        )
        self.lead = Lead.objects.create(
            first_name="Ada",
            last_name="Lovelace",
            email="ada@example.com",
            lead_source="website",
            lead_owner=self.user,
            lead_status=status,
            company=self.company,
        )
        content_type = HorillaContentType.objects.get_for_model(Lead)
        self.region, self.budget = (
            CustomFieldDefinition.objects.create(
                name=name,
                field_type=field_type,
                content_type=content_type,
                company=self.company,
            )
            for name, field_type in (("Region", "small_text"), ("Budget", "number"))
        )
        self.region_key = f"cf_{self.region.pk}"
        self.budget_key = f"cf_{self.budget.pk}"
        self.client.force_login(self.user)
        self.query = "?detail_url_name=leads_detail&pipeline_field=lead_status"
        self.url_kwargs = {
            "pk": self.lead.pk,
            "app_label": "leads",
            "model_name": "lead",
        }

    def choose_details(self, *names):
        """Save ``names`` as the fields of the user's Details tab."""
        DetailFieldVisibility.all_objects.create(
            user=self.user,
            app_label="leads",
            model_name="lead",
            url_name="leads_detail",
            header_fields=[["Email", "email"]],
            details_fields=[[name, name] for name in names],
        )

    def shown_fields(self, response):
        """Names of the fields in ``response``, in the order they are shown."""
        self.assertEqual(response.status_code, 200)
        return re.findall(r'id="field-(\w+)"', response.content.decode())

    def details_fields(self):
        """Fields of the Details tab."""
        url = reverse("leads:leads_details_tab", kwargs={"pk": self.lead.pk})
        return self.shown_fields(
            self.client.get(url + self.query, HTTP_HX_REQUEST="true")
        )

    def edit_fields(self):
        """Fields of the Edit Details form."""
        url = reverse("generics:edit_all_fields", kwargs=self.url_kwargs)
        return self.shown_fields(
            self.client.get(url + self.query, HTTP_HX_REQUEST="true")
        )

    def save(self, data):
        """Post ``data`` to the Edit Details form."""
        url = reverse("generics:update_all_fields", kwargs=self.url_kwargs)
        return self.client.post(url + self.query, data, HTTP_HX_REQUEST="true")

    def test_a_custom_field_keeps_its_place(self):
        """A custom field between model fields stays there while editing."""
        names = ["first_name", self.budget_key, "email", self.region_key, "last_name"]
        self.choose_details(*names)
        self.assertEqual(self.details_fields(), names)
        self.assertEqual(self.edit_fields(), names)

    def test_a_removed_custom_field_stays_out(self):
        """A custom field left out of the Details tab isn't offered for editing."""
        names = ["first_name", self.region_key, "email"]
        self.choose_details(*names)
        self.assertEqual(self.details_fields(), names)
        self.assertEqual(self.edit_fields(), names)

    def test_custom_fields_come_last_without_a_saved_choice(self):
        """With the default layout both show the custom fields after the others."""
        details = self.details_fields()
        self.assertEqual(details[-2:], [self.region_key, self.budget_key])
        self.assertEqual(self.edit_fields(), details)

    def test_the_order_stays_after_a_refused_save(self):
        """The form that comes back with an error has the same order."""
        names = ["first_name", self.budget_key, "email", self.region_key]
        self.choose_details(*names)
        response = self.save({"first_name": "Grace", "email": "not an address"})
        self.assertTemplateUsed(response, "partials/edit_all_fields.html")
        self.assertEqual(self.shown_fields(response), names)

    def test_a_custom_field_between_model_fields_is_saved(self):
        """Every field of the form is saved, wherever it is shown."""
        self.choose_details("first_name", self.region_key, "last_name")
        self.save({"first_name": "Grace", self.region_key: "North"})
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.first_name, "Grace")
        value = CustomFieldValue.objects.get(
            field_definition=self.region, object_id=self.lead.pk
        )
        self.assertEqual(value.value_text, "North")

    @skipUnless(
        apps.is_installed("horilla.contrib.mobile"),
        "horilla.contrib.mobile is not installed",
    )
    def test_the_phone_form_has_the_same_order(self):
        """The phone's edit page places the custom fields like the desktop."""
        names = ["first_name", self.budget_key, "email"]
        self.choose_details(*names)
        url = reverse(
            "mobile:edit_record",
            kwargs={
                "app_label": "leads",
                "model_name": "lead",
                "pk": self.lead.pk,
            },
        )
        response = self.client.get(url)
        self.assertEqual(
            [field["name"] for field in response.context["fields"]], names
        )
