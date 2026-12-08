"""
Contacts in the optional phone mode (``horilla.contrib.mobile``), with the
settings in ``contacts/mobile.py``. Skipped when the mobile app isn't
installed.
"""

# Standard library imports
from datetime import timedelta
from unittest import skipUnless

# Third-party imports (Django)
from django.contrib.auth.models import Permission
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.contrib.contenttypes.models import ContentType
from django.test import RequestFactory, TestCase
from django.utils import translation
from login_history.models import post_login, post_logout

# First party imports (Horilla)
from horilla.apps import apps
from horilla.auth.models import User
from horilla.contrib.core.models import Company
from horilla.contrib.utils.middlewares import _thread_local
from horilla.utils import timezone
from horilla_crm.contacts.forms import ContactFormClass, ContactSingleForm
from horilla_crm.contacts.models import Contact

MOBILE_INSTALLED = apps.is_installed("horilla.contrib.mobile")


@skipUnless(MOBILE_INSTALLED, "horilla.contrib.mobile is not installed")
class ContactOnThePhoneTests(TestCase):
    """A contact owner finds, opens and calls their contact on the phone."""

    @classmethod
    def setUpClass(cls):
        """Disconnect the login/logout signals so that the test client can log in."""
        super().setUpClass()
        # django-login-history reads request.META['HTTP_USER_AGENT'] on
        # login/logout, which the test client's bare request doesn't set.
        user_logged_in.disconnect(post_login)
        user_logged_out.disconnect(post_logout)

    @classmethod
    def tearDownClass(cls):
        """Reconnect the login/logout signals so that the test client can log in."""
        user_logged_in.connect(post_login)
        user_logged_out.connect(post_logout)
        super().tearDownClass()

    def setUp(self):
        """Set up a company, a seller user, and an contact owned by that user."""

        self.company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.seller = User.objects.create_user(
            username="seller",
            email="seller@example.com",
            password="pass",
            company=self.company,
        )
        permission, _created = Permission.objects.get_or_create(
            codename="view_own_contact",
            content_type=ContentType.objects.get_for_model(Contact),
            defaults={"name": "Can view own contact"},
        )
        self.seller.user_permissions.add(permission)
        self.contact = Contact.objects.create(
            first_name="Maryam",
            last_name="Tavakoli",
            title="CFO",
            email="maryam@example.com",
            contact_number="0912 000 1111",
            secondary_contact_number="021 2222 3333",
            contact_owner=self.seller,
            company=self.company,
        )
        self.client.force_login(self.seller)

    def test_the_list_shows_the_name_the_job_title_and_a_call_button(self):
        """The contact list page shows the contacts's job title and a call button."""

        response = self.client.get("/m/records/", {"model": "contacts.contact"})
        self.assertContains(response, "Maryam Tavakoli")
        self.assertContains(response, "<bdi>CFO</bdi>")
        self.assertContains(response, 'href="tel:09120001111"')

    def test_two_numbers_ask_which_one_to_call(self):
        """The contact detail page opens and shows a call button."""

        response = self.client.get(f"/m/records/contacts/contact/{self.contact.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["phones"]), 2)
        self.assertContains(response, 'href="mailto:maryam@example.com"')


class ContactStateLabelTests(TestCase):
    """The contact forms swap address_state for a subdivision select; it keeps
    the model field's translated label instead of Django's "Address state"."""

    def setUp(self):
        company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        user = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=company,
        )
        self.request = RequestFactory().get("/")
        self.request.user = user
        _thread_local.request = self.request
        self.addCleanup(delattr, _thread_local, "request")

    def test_state_label_comes_from_the_model(self):
        """The label is the model's verbose_name and follows the active language."""
        verbose_name = Contact._meta.get_field("address_state").verbose_name
        for form_class in (ContactFormClass, ContactSingleForm):
            with self.subTest(form=form_class.__name__):
                label = form_class(request=self.request).fields["address_state"].label
                self.assertEqual(label, verbose_name)
                with translation.override("fa"):
                    self.assertEqual(str(label), "استان")


class ContactBirthDateAndScoreTests(TestCase):
    """The birth date may not be in the future, and the score is never typed in."""

    def setUp(self):
        company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        user = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=company,
        )
        self.request = RequestFactory().get("/")
        self.request.user = user
        _thread_local.request = self.request
        self.addCleanup(delattr, _thread_local, "request")

    def test_future_birth_dates_are_rejected(self):
        """Tomorrow fails on birth_date; today, a past date and no date pass."""
        from django.core.exceptions import ValidationError

        today = timezone.localdate()
        tomorrow = today + timedelta(days=1)
        with self.assertRaises(ValidationError) as caught:
            Contact(first_name="Maryam", birth_date=tomorrow).clean()
        self.assertIn("birth_date", caught.exception.message_dict)
        for value in (today, today - timedelta(days=365), None):
            with self.subTest(value=value):
                Contact(first_name="Maryam", birth_date=value).clean()

    def test_the_form_reports_the_error_on_the_birth_date_field(self):
        """Both contact forms put the error on birth_date, once, when it is tomorrow."""
        tomorrow = timezone.localdate() + timedelta(days=1)
        for form_class in (ContactFormClass, ContactSingleForm):
            with self.subTest(form=form_class.__name__):
                form = form_class(
                    {"birth_date": tomorrow.isoformat()}, request=self.request
                )
                form.is_valid()
                self.assertEqual(
                    form.errors["birth_date"], ["Birth date cannot be in the future."]
                )

    def test_the_score_is_not_on_either_form(self):
        """Neither the multi-step nor the single contact form offers the score."""
        for form_class in (ContactFormClass, ContactSingleForm):
            with self.subTest(form=form_class.__name__):
                form = form_class(request=self.request)
                self.assertNotIn("contact_score", form.fields)


class ContactEditDetailsValidationTests(TestCase):
    """Edit Details on the Details tab runs the contact's own validation."""

    def setUp(self):
        from django.contrib.auth.signals import user_logged_in
        from login_history.models import post_login

        company = Company.objects.create(
            name="Acme", email="acme@example.com", country="US"
        )
        self.user = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass",
            company=company,
        )
        # django-login-history reads request.META['HTTP_USER_AGENT'] on login,
        # which the test client's bare request doesn't set.
        user_logged_in.disconnect(post_login)
        self.addCleanup(user_logged_in.connect, post_login)
        self.client.force_login(self.user)
        self.contact = Contact.objects.create(
            first_name="Maryam",
            last_name="Test",
            company=company,
            contact_owner=self.user,
        )

    def _edit(self, **values):
        from django.urls import reverse

        url = reverse(
            "generics:update_all_fields",
            kwargs={
                "pk": self.contact.pk,
                "app_label": "contacts",
                "model_name": "Contact",
            },
        )
        return self.client.post(url, values, HTTP_HX_REQUEST="true")

    def test_a_future_birth_date_is_rejected_and_not_saved(self):
        """The error shows on the form and the birth date stays empty."""
        tomorrow = timezone.localdate() + timedelta(days=1)
        response = self._edit(birth_date=tomorrow.isoformat())
        self.assertContains(response, "Birth date cannot be in the future.")
        self.contact.refresh_from_db()
        self.assertIsNone(self.contact.birth_date)

    def test_a_past_birth_date_is_saved(self):
        """A valid birth date is saved as before."""
        self._edit(birth_date="1990-05-04")
        self.contact.refresh_from_db()
        self.assertEqual(self.contact.birth_date.isoformat(), "1990-05-04")
