"""
Models for managing contacts in the CRM system, including contact details,
"""

# Third-party imports (Django)
from django.conf import settings
from django.dispatch import receiver

# Third-party imports (other)
from django_countries.fields import CountryField

# First party imports (Horilla)
from horilla.apps import apps
from horilla.contrib.core.models import HorillaCoreModel
from horilla.contrib.utils.middlewares import _thread_local
from horilla.core.exceptions import ValidationError
from horilla.db import models
from horilla.db.models.signals import pre_save
from horilla.urls import reverse_lazy
from horilla.utils import timezone
from horilla.utils.choices import LANGUAGE_CHOICES
from horilla.utils.translation import gettext_lazy as _

# Local imports
from horilla_crm.scoring_rules.utils import compute_score

CONTACT_SOURCE_CHOICES = [
    ("web", _("Web")),
    ("phone_inquiry", _("Phone Inquiry")),
    ("partner_referral", _("Partner Referral")),
    ("purchased_list", _("Purchased List")),
    ("email", _("Email")),
    ("other", _("Other")),
]


class Contact(HorillaCoreModel):
    """Django model for Contact object."""

    IMPORT_MATCH_FIELDS = "email"

    STATE_FIELD_NAME = "address_state"
    COUNTRY_FIELD_NAME = "address_country"

    contact_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        verbose_name=_("Contact Owner"),
        related_name="owned_contacts",
    )
    title = models.CharField(
        verbose_name=_("Title"), max_length=100, blank=True, null=True
    )
    first_name = models.CharField(verbose_name=_("First Name"), max_length=80)
    last_name = models.CharField(verbose_name=_("Last Name"), max_length=80)
    email = models.EmailField(verbose_name=_("Email"), max_length=100)
    contact_number = models.CharField(
        verbose_name=_("Contact Number"), max_length=40, blank=True, null=True
    )
    secondary_contact_number = models.CharField(
        verbose_name=_("Secondary Contact Number"), max_length=40, blank=True, null=True
    )
    address_country = CountryField(verbose_name=_("Country"), blank=True, default="")
    address_state = models.CharField(
        verbose_name=_("State"), max_length=100, blank=True, null=True
    )
    address_city = models.CharField(
        verbose_name=_("City"), max_length=100, blank=True, null=True
    )
    address_zip = models.CharField(
        verbose_name=_("Zip"), max_length=20, blank=True, null=True
    )
    parent_contact = models.ForeignKey(
        "self",
        verbose_name=_("Parent Contact"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="child_contacts",
    )
    contact_source = models.CharField(
        verbose_name=_("Contact Source"),
        max_length=50,
        choices=CONTACT_SOURCE_CHOICES,
        blank=True,
        null=True,
    )
    description = models.TextField(verbose_name=_("Description"), blank=True, null=True)
    birth_date = models.DateField(verbose_name=_("Birth Date"), blank=True, null=True)
    assistant = models.CharField(
        verbose_name=_("Assistant"), max_length=100, blank=True, null=True
    )
    assistant_contact_number = models.CharField(
        verbose_name=_("Assistant Contact Number"), max_length=40, blank=True, null=True
    )
    languages = models.CharField(
        verbose_name=_("Languages"),
        max_length=100,
        choices=LANGUAGE_CHOICES,
        blank=True,
        null=True,
    )
    is_primary = models.BooleanField(verbose_name=_("Is Primary"), default=False)
    contact_score = models.IntegerField(default=0, verbose_name=_("Contact Score"))
    message_id = models.CharField(
        max_length=255, unique=True, null=True, blank=True, editable=False
    )

    OWNER_FIELDS = ["contact_owner"]

    # Icons shown beside values on kanban and card views
    FIELD_ICONS = {
        "get_account_name": "fa-building",
        "email": "fa-envelope",
        "contact_number": "fa-phone",
        "birth_date": "fa-cake-candles",
        "contact_owner": "fa-user-tie",
        "title": "fa-id-badge",
        "first_name": "fa-user",
        "last_name": "fa-user",
        "secondary_contact_number": "fa-phone-volume",
        "address_country": "fa-flag",
        "address_state": "fa-location-dot",
        "address_city": "fa-city",
        "address_zip": "fa-location-dot",
        "parent_contact": "fa-sitemap",
        "contact_source": "fa-bullseye",
        "description": "fa-align-left",
        "assistant": "fa-user-group",
        "assistant_contact_number": "fa-phone-volume",
        "languages": "fa-language",
        "is_primary": "fa-star",
        "contact_score": "fa-star",
    }
    # Reverse relations whose rows must not be merged into the History tab.
    FULL_HISTORY_EXCLUDE = ["converted_from_leads"]

    def get_history_sources(self):
        """Converted leads whose activities, notes and emails also show here."""
        return list(self.converted_from_leads.all())

    class Meta:
        """Meta options for the Contact model."""

        verbose_name = _("Contact")
        verbose_name_plural = _("Contacts")

    def __str__(self):
        return f"{self.first_name or ''} {self.last_name}".strip()

    def get_full_name(self):
        """Return the contact's first and last name, e.g. for kanban card titles."""
        return str(self)

    def get_account_name(self):
        """Return the name of the first account this contact is linked to."""
        relation = self.account_relationships.select_related("account").first()
        return relation.account.name if relation else ""

    def get_edit_url(self):
        """
        This method to get edit url
        """
        return reverse_lazy(
            "contacts:contact_single_update_form", kwargs={"pk": self.pk}
        )

    def get_delete_related_contact_url(self):
        """
        this method is to get related account delete url
        """
        try:
            account = None
            request = getattr(_thread_local, "request", None)
            if request and hasattr(request, "resolver_match"):
                object_id = request.resolver_match.kwargs.get("pk")
                if object_id:
                    model = apps.get_model("accounts", "Account")
                    account = model.objects.get(pk=object_id)
            ocr = None
            if account:
                ocr = self.account_relationships.get(account=account)

            return ocr.get_delete_url() if ocr else None
        except (Contact.DoesNotExist, AttributeError):
            return None

    def get_edit_account_contact_relation_url(self, account=None):
        """This method retrieves the edit URL for the account contact role."""
        try:
            request = getattr(_thread_local, "request", None)
            if request and hasattr(request, "resolver_match"):
                object_id = request.resolver_match.kwargs.get("pk")
                if object_id:
                    model = apps.get_model("accounts", "Account")
                    account = model.objects.get(pk=object_id)
            ocr = None
            if account:
                ocr = self.account_relationships.get(account=account)

            return ocr.get_edit_account_contact_relation() if ocr else None
        except Exception:
            return None

    def get_delete_url(self):
        """
        this method to get delete url for contact
        """
        return reverse_lazy("contacts:contact_delete", kwargs={"pk": self.pk})

    def get_child_contact_delete_url(self):
        """
        this method to get delete url for child contact
        """
        return reverse_lazy("contacts:delete_child_contacts", kwargs={"pk": self.pk})

    def get_link_leads_url(self):
        """
        This method to get the url that links converted leads to this contact
        """
        return reverse_lazy("leads:link_leads_to_contact", kwargs={"pk": self.pk})

    def get_change_owner_url(self):
        """
        This method to get change owner url
        """

        return reverse_lazy("contacts:contact_change_owner", kwargs={"pk": self.pk})

    def get_duplicate_url(self):
        """
        This method to get edit url
        """
        return reverse_lazy(
            "contacts:contact_single_update_form", kwargs={"pk": self.pk}
        )

    def clean(self):
        """Validate the birth date and that parent_contact does not create a circular hierarchy."""
        if self.birth_date and self.birth_date > timezone.localdate():
            raise ValidationError(
                {"birth_date": _("Birth date cannot be in the future.")}
            )
        if self.parent_contact_id:
            ancestor = self.parent_contact
            while ancestor is not None:
                if ancestor.pk == self.pk:
                    raise ValidationError(
                        {
                            "parent_contact": _(
                                "Invalid parent contact. This relationship would create a circular hierarchy."
                            )
                        }
                    )
                ancestor = ancestor.parent_contact

    def save(self, *args, **kwargs):
        if self.parent_contact_id:
            ancestor = self.parent_contact
            visited = set()
            while ancestor is not None:
                if ancestor.pk in visited or ancestor.pk == self.pk:
                    raise ValidationError(
                        _(
                            "Invalid parent contact. This relationship would create a circular hierarchy."
                        )
                    )
                visited.add(ancestor.pk)
                ancestor = ancestor.parent_contact
        super().save(*args, **kwargs)

    def get_detail_url(self):
        """
        This method to get detail view url
        """

        return reverse_lazy("contacts:contact_detail_view", kwargs={"pk": self.pk})

    def get_opportunity_contact_role_edit_url(self, opportunity=None):
        """This method retrieves the edit URL for the opportunity contact role."""
        try:
            request = getattr(_thread_local, "request", None)
            if request and hasattr(request, "resolver_match"):
                object_id = request.resolver_match.kwargs.get("pk")
                if object_id:
                    model = apps.get_model("opportunities", "Opportunity")
                    opportunity = model.objects.get(pk=object_id)
            ocr = None
            if opportunity:
                ocr = self.opportunity_roles.get(opportunity=opportunity)

            return ocr.get_edit_url() if ocr else None
        except Exception:
            return None

    def get_opportunity_contact_role_delete_url(self, opportunity=None):
        """This method retrieves the delete URL for the opportunity contact role."""
        try:
            request = getattr(_thread_local, "request", None)
            if request and hasattr(request, "resolver_match"):
                object_id = request.resolver_match.kwargs.get("pk")
                if object_id:
                    model = apps.get_model("opportunities", "Opportunity")
                    opportunity = model.objects.get(pk=object_id)
            ocr = None
            if opportunity:
                ocr = self.opportunity_roles.get(opportunity=opportunity)

            return ocr.get_delete_url() if ocr else None
        except Exception:
            return None


@receiver(pre_save, sender=Contact)
def update_contact_score(sender, instance, **_kwargs):
    """
    Signal to update the contact's score before saving.
    Computes and assigns a score using `compute_score`.
    """
    instance.contact_score = compute_score(instance)


class ContactAccountRelationship(HorillaCoreModel):
    """
    Represents the relationship between a contact and an account.
    Stores the linked contact, associated account, and optional role.
    """

    contact = models.ForeignKey(
        Contact,
        on_delete=models.CASCADE,
        related_name="account_relationships",
        verbose_name=_("Contact"),
    )
    account = models.ForeignKey(
        "accounts.Account",
        on_delete=models.CASCADE,
        related_name="contact_relationships",
        verbose_name=_("Account"),
    )
    role = models.ForeignKey(
        "core.CustomerRole",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Customer Role"),
    )

    class Meta:
        """Ensure unique contact–account pairs and define verbose names."""

        unique_together = ("contact", "account")
        verbose_name = _("Contact Account Relationship")
        verbose_name_plural = _("Contact Account Relationships")

    def __str__(self):
        return f"{self.contact} - {self.account} ({self.role})"

    def _related_records(self):
        """The two records this link joins; either may manage it."""
        return [side for side in (self.contact, self.account) if side is not None]

    def is_change_granted(self, user):
        """owner_method hook: the user may change the contact or the account."""
        from horilla.contrib.generics.views.details import check_record_change_access

        return any(check_record_change_access(user, r) for r in self._related_records())

    def is_delete_granted(self, user):
        """owner_method hook: the user may remove items under the contact or the account."""
        from horilla.contrib.generics.views.details import check_child_delete_access

        return any(check_child_delete_access(user, r) for r in self._related_records())

    def get_edit_account_contact_relation(self):
        """
        This method is to get the update url for contact account relation
        """

        return reverse_lazy(
            "accounts:edit_account_contact_relation", kwargs={"pk": self.pk}
        )

    def get_edit_url_contact_account(self):
        """
        This method is to gte the update url for contact account relation
        """

        return reverse_lazy(
            "contacts:edit_contact_account_relation", kwargs={"pk": self.pk}
        )

    def get_detail_url(self):
        """
        This method to get detail view url of contact
        """
        url = self.contact.get_detail_url()
        return url

    def get_delete_url(self):
        """
        this methos is to get related account delete url
        """
        return reverse_lazy("contacts:delete_related_accounts", kwargs={"pk": self.pk})

    def get_detail_view_url(self):
        """
        This method to get detail view url
        """
        return self.account.get_detail_url()
