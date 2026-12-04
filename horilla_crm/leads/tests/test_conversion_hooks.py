"""LeadConversionView's public steps, which extensions may override."""

from unittest import mock

from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.test import TestCase
from login_history.models import post_login, post_logout

from horilla.auth.models import User
from horilla.contrib.core.models import Company
from horilla.urls import reverse
from horilla_crm.leads.models import Lead, LeadStatus
from horilla_crm.leads.views.lead_conversion import LeadConversionView
from horilla_crm.opportunities.models import OpportunityStage

HTMX = {"HTTP_HX_REQUEST": "true"}


class LeadConversionHookTests(TestCase):
    """Conversion runs through process_* and get_missing_convert_targets()."""

    def setUp(self):
        user_logged_in.disconnect(post_login)
        user_logged_out.disconnect(post_logout)
        self.addCleanup(user_logged_in.connect, post_login)
        self.addCleanup(user_logged_out.connect, post_logout)
        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.user = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=self.company,
        )
        status = LeadStatus.all_objects.create(
            name="New", order=1, probability=10, company=self.company
        )
        LeadStatus.all_objects.create(
            name="Won", order=2, probability=100, is_final=True, company=self.company
        )
        OpportunityStage.all_objects.create(
            name="Prospecting", order=1, probability=10, company=self.company
        )
        self.lead = Lead.all_objects.create(
            title="Deal",
            first_name="Ada",
            last_name="Lovelace",
            email="ada@example.com",
            lead_company="Prospect",
            lead_owner=self.user,
            lead_status=status,
            company=self.company,
        )
        self.client.force_login(self.user)
        session = self.client.session
        session["active_company_id"] = self.company.pk
        session.save()
        self.url = reverse("leads:convert_lead", kwargs={"pk": self.lead.pk})

    def convert(self):
        """POST a create-new Account/Contact/Opportunity conversion for the lead."""
        return self.client.post(
            self.url,
            {
                "account_action": "create_new",
                "account_name": "Prospect",
                "contact_action": "create_new",
                "first_name": "Ada",
                "last_name": "Lovelace",
                "opportunity_action": "create_new",
                "opportunity_name": "Prospect deal",
                "owner": self.user.pk,
            },
            **HTMX,
        )

    def test_each_step_is_a_public_method(self):
        """Conversion calls each public process_* step and the permission check once."""
        steps = ("process_account", "process_contact", "process_opportunity")
        patches = {
            name: mock.patch.object(
                LeadConversionView,
                name,
                autospec=True,
                side_effect=getattr(LeadConversionView, name),
            )
            for name in (*steps, "check_conversion_permissions")
        }
        mocks = {name: patcher.start() for name, patcher in patches.items()}
        self.addCleanup(mock.patch.stopall)
        self.convert()
        self.lead.refresh_from_db()
        self.assertTrue(self.lead.is_convert)
        for name, called in mocks.items():
            with self.subTest(step=name):
                called.assert_called_once()

    def test_missing_targets_come_from_the_view(self):
        """The no-permission page uses the view's get_missing_convert_targets()."""
        with mock.patch.object(
            LeadConversionView, "get_missing_convert_targets", return_value=["X"]
        ):
            response = self.client.get(self.url, **HTMX)
        self.assertTemplateUsed(response, "lead_convert_no_permission.html")

    def test_missing_targets_follow_a_module_patch(self):
        """A patch of core.missing_convert_targets reaches the convert view."""
        view = LeadConversionView()
        view.request = mock.Mock(user=self.user)
        with mock.patch(
            "horilla_crm.leads.views.core.missing_convert_targets",
            return_value=["Accounts"],
        ) as patched:
            self.assertEqual(view.get_missing_convert_targets(), ["Accounts"])
        patched.assert_called_once_with(self.user)
