"""
Tests for the calls app
"""

from unittest.mock import patch

# Third-party imports (Django)
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory, SimpleTestCase, TestCase

# First party imports (Horilla)
from horilla.web import QueryDict

# Local imports
from .forms import CallAccessRolesForm, CallAccessUsersForm, CallProviderForm
from .models import AgentMapping, CallIntegrationSetting, CallProvider
from .views.core import CallUserSettingsView


class CallAccessSelectionRequiredTests(SimpleTestCase):
    """Choosing Specific Roles / Specific Users needs at least one pick."""

    @staticmethod
    def _form(form_class, field, values):
        post = QueryDict(mutable=True)
        post.setlist(field, values)
        return form_class(post)

    def test_roles_are_required(self):
        """Saving Specific Roles with no role selected is an error on the field."""
        form = self._form(CallAccessRolesForm, "allowed_roles", [])
        self.assertFalse(form.is_valid())
        self.assertEqual(
            [str(e) for e in form.errors["allowed_roles"]],
            ["Select at least one role."],
        )

    def test_users_are_required(self):
        """Saving Specific Users with no user selected is an error on the field."""
        form = self._form(CallAccessUsersForm, "allowed_users", [])
        self.assertFalse(form.is_valid())
        self.assertEqual(
            [str(e) for e in form.errors["allowed_users"]],
            ["Select at least one user."],
        )

    def test_fields_are_marked_required(self):
        """The forms show the required asterisk."""
        self.assertTrue(CallAccessRolesForm().fields["allowed_roles"].required)
        self.assertTrue(CallAccessUsersForm().fields["allowed_users"].required)


class CallProviderTokenRequiredTests(SimpleTestCase):
    """A new provider needs its auth token; editing one keeps the stored token."""

    @staticmethod
    def _form(provider_type="twilio", instance=None, **extra):
        data = {
            "name": "Main",
            "provider_type": provider_type,
            "status": "inactive",
            "caller_id": "+15005550006",
            **extra,
        }
        return CallProviderForm(data, instance=instance)

    def test_token_is_required_when_adding(self):
        """Adding a provider without a token is an error on the token field."""
        form = self._form()
        self.assertFalse(form.is_valid())
        self.assertIn("api_secret", form.errors)

    def test_token_is_not_required_for_the_mock_provider(self):
        """The Mock testing provider has no token."""
        form = self._form("mock")
        form.is_valid()
        self.assertNotIn("api_secret", form.errors)

    def test_token_may_stay_blank_when_editing(self):
        """An existing provider keeps its stored token when the field is blank."""
        form = self._form(instance=CallProvider(pk=1, name="Main"))
        form.is_valid()
        self.assertNotIn("api_secret", form.errors)


class CallerIdRequiredOnSaveTests(TestCase):
    """My Settings -> Calls: a blank Caller ID is refused; a real one is saved trimmed."""

    def setUp(self):
        from horilla.auth.models import User
        from horilla.contrib.core.models import Company
        from horilla.contrib.utils.middlewares import _thread_local

        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.user = User.objects.create_user(
            username="agent",
            email="agent@example.com",
            password="pass",
            company=self.company,
        )
        _thread_local.request = RequestFactory().get("/")
        _thread_local.request.user = self.user
        self.addCleanup(delattr, _thread_local, "request")
        self.provider = CallProvider.objects.create(
            name="Main",
            provider_type=CallProvider.PROVIDER_TWILIO,
            status=CallProvider.STATUS_ACTIVE,
            company=self.company,
        )

    def _save(self, agent_id):
        request = RequestFactory().post(
            "/",
            {"provider_id": self.provider.pk, "action": "save", "agent_id": agent_id},
        )
        request.user = self.user
        request.session = {}
        request._messages = FallbackStorage(request)
        with patch("calls.views.core.render") as render, patch(
            "calls.views.core.get_active_company", return_value=self.company
        ), patch.object(CallIntegrationSetting, "user_can_access", return_value=True):
            CallUserSettingsView.as_view()(request)
        self.assertTrue(render.called)
        return [str(m) for m in request._messages]

    def test_a_blank_caller_id_is_not_saved(self):
        """Empty and whitespace-only values leave no mapping and show an error."""
        for value in ("", "   "):
            with self.subTest(value=value):
                messages = self._save(value)
                self.assertFalse(
                    AgentMapping.all_objects.filter(user=self.user).exists()
                )
                self.assertEqual(
                    messages, ["Caller ID is required. Your changes were not saved."]
                )

    def test_a_caller_id_is_saved_without_surrounding_spaces(self):
        """A real number is stored, trimmed."""
        self._save("  +12125551234 ")
        mapping = AgentMapping.all_objects.get(user=self.user)
        self.assertEqual(mapping.agent_id, "+12125551234")
