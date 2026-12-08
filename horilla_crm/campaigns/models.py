"""
Defines models for managing marketing campaigns and their members.
Includes campaign details, ownership, and member (lead/contact) associations.
Provides URL helpers and validation for campaign-related operations.
"""

# Standard library imports
import logging

# Third-party imports (Django)
from django.conf import settings

# First party imports (Horilla)
from horilla.apps import apps
from horilla.contrib.core.models import HorillaCoreModel
from horilla.contrib.utils.middlewares import _thread_local
from horilla.core.exceptions import ValidationError
from horilla.db import models
from horilla.urls import reverse_lazy
from horilla.utils.translation import gettext_lazy as _

logger = logging.getLogger(__name__)


class CampaignMember(HorillaCoreModel):
    """
    Model representing a member (Lead or Contact) associated with a campaign.
    """

    CAMPAIGN_MEMBER_STATUS = [
        ("planned", _("Planned")),
        ("sent", _("Sent")),
        ("recieved", _("Recieved")),
        ("responded", _("Responded")),
    ]
    MEMBER_TYPE_CHOICES = [
        ("lead", _("Lead")),
        ("contact", _("Contact")),
    ]
    campaign = models.ForeignKey(
        "Campaign",
        on_delete=models.CASCADE,
        related_name="members",
        verbose_name=_("Campaign"),
    )
    lead = models.ForeignKey(
        "leads.Lead",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="lead_campaign_members",
        verbose_name=_("Lead"),
    )
    member_status = models.CharField(
        max_length=20,
        choices=CAMPAIGN_MEMBER_STATUS,
        db_index=True,
        verbose_name=_("Member Status"),
    )
    contact = models.ForeignKey(
        "contacts.Contact",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contact_campaign_members",
        verbose_name=_("Contact"),
    )
    member_type = models.CharField(
        max_length=10,
        choices=MEMBER_TYPE_CHOICES,
        verbose_name=_("Type"),
        default="lead",
    )

    OWNER_FIELDS = ["created_by"]

    def is_owned_by(self, user):
        """Check if this campaign member is owned by the user"""
        if self.lead and hasattr(self.lead, "lead_owner"):
            return self.lead.lead_owner == user
        if self.contact and hasattr(self.contact, "contact_owner"):
            return self.contact.contact_owner == user
        return False

    @classmethod
    def user_has_owned_members(cls, user):
        """Check if user owns any campaign members"""
        return cls.objects.filter(
            models.Q(lead__lead_owner=user) | models.Q(contact__contact_owner=user)
        ).exists()

    def get_detail_view(self):
        """
        Returns the detail view URL for the associated Lead or Contact based on member_type.
        """
        try:
            if self.member_type == "lead":
                model_instance = self.lead
                if model_instance and hasattr(model_instance, "get_detail_url"):
                    return model_instance.get_detail_url()
            elif self.member_type == "contact":
                model_instance = self.contact
                if model_instance and hasattr(model_instance, "get_detail_url"):
                    return model_instance.get_detail_url()

            return "#"
        except Exception as e:
            logger.error(e)
            return "#"

    def get_detail_view_of_contact_campaign(self):
        """
        Method to get the detail view url of the campaign for contact related campaigns
        """

        model_instance = self.campaign
        if model_instance and hasattr(model_instance, "get_detail_view_url"):
            return model_instance.get_detail_view_url()
        return None

    def get_edit_url(self):
        """
        This method to get edit url
        """
        return reverse_lazy("campaigns:edit_campaign_member", kwargs={"pk": self.pk})

    def get_edit_campaign_member(self):
        """
        This method to get edit url
        """
        return reverse_lazy(
            "campaigns:edit_added_campaign_members", kwargs={"pk": self.pk}
        )

    def get_delete_url(self):
        """
        This method to get delete url
        """
        return reverse_lazy("campaigns:delete_campaign_member", kwargs={"pk": self.pk})

    def get_edit_contact_to_campaign_url(self):
        """
        This method to get the edit url for add contact to camapign
        """

        return reverse_lazy(
            "campaigns:edit_contact_to_campaign", kwargs={"pk": self.pk}
        )

    def get_delete_contact_to_campaign_url(self):
        """
        This method is to get delete url for added contact to campaign
        """

        return reverse_lazy(
            "campaigns:delete_campaign_contact_member", kwargs={"pk": self.pk}
        )

    def get_title(self):
        """
        Return the appropriate title based on member_type.
        """
        if self.member_type == "lead" and self.lead:
            return self.lead.title
        if self.member_type == "contact" and self.contact:
            return str(self.contact)
        return None

    def __str__(self):
        if self.member_type == "lead" and self.lead:
            return f"{self.lead} in {self.campaign}"
        if self.member_type == "contact" and self.contact:
            return f"{self.contact} in {self.campaign}"
        return f"Unknown member in {self.campaign}"

    class Meta:
        """
        Meta class for CampaignMember model
        """

        verbose_name = _("Campaign Member")
        verbose_name_plural = _("Campaign Members")

    def clean(self):
        """
        Custom validation to check for duplicates
        """
        super().clean()

        # Check for duplicate lead in same campaign
        if self.member_type == "lead" and self.lead and self.campaign_id:
            existing = CampaignMember.objects.filter(
                campaign=self.campaign, lead=self.lead
            ).exclude(pk=self.pk if self.pk else None)

            if existing.exists():
                raise ValidationError(_("This lead already has this campaign."))

        # Check for duplicate contact in same campaign
        elif self.member_type == "contact" and self.contact and self.campaign_id:
            existing = CampaignMember.objects.filter(
                campaign=self.campaign, contact=self.contact
            ).exclude(pk=self.pk if self.pk else None)

            if existing.exists():
                raise ValidationError(_("This contact already has this campaign."))

    @property
    def campaign_type_display(self):
        """
        Function to return campaign type display
        """
        if self.campaign:
            return self.campaign.get_campaign_type_display()
        return ""

    def save(self, *args, **kwargs):
        """
        Override save method to update campaign's responses_in_campaign when member_status is 'responded'.
        """
        is_new = not self.pk
        old_status = None
        if not is_new:
            try:
                old_instance = CampaignMember.objects.get(pk=self.pk)
                old_status = old_instance.member_status
            except CampaignMember.DoesNotExist:
                pass

        super().save(*args, **kwargs)

        if self.campaign and (is_new or old_status != self.member_status):
            if self.member_status == "responded":
                self.campaign.responses_in_campaign = self.campaign.members.filter(
                    member_status="responded"
                ).count()
                self.campaign.save(update_fields=["responses_in_campaign"])


class Campaign(HorillaCoreModel):
    """
    Model representing a marketing campaign.
    """

    CAMPAIGN_STATUS_CHOICES = [
        ("new", _("New")),
        ("planned", _("Planned")),
        ("in_progress", _("In Progress")),
        ("completed", _("Completed")),
        ("aborted", _("Aborted")),
    ]

    CAMPAIGN_TYPE_CHOICES = [
        ("email", _("Email")),
        ("event", _("Event")),
        ("social_media", _("Social Media")),
        ("other", _("Other")),
        ("webinar", _("Webinar")),
        ("referral", _("Referral")),
        ("advertisement", _("Advertisement")),
    ]

    campaign_name = models.CharField(max_length=255, verbose_name=_("Campaign Name"))
    campaign_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        verbose_name=_("Campaign Owner"),
        related_name="campaign",
    )
    status = models.CharField(
        max_length=20,
        choices=CAMPAIGN_STATUS_CHOICES,
        default="planned",
        verbose_name=_("Status"),
    )
    campaign_type = models.CharField(
        max_length=20, choices=CAMPAIGN_TYPE_CHOICES, verbose_name=_("Type")
    )
    start_date = models.DateField(blank=True, null=True, verbose_name=_("Start Date"))
    end_date = models.DateField(null=True, blank=True, verbose_name=_("End Date"))
    expected_revenue = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name=_("Expected Revenue"),
    )
    budget_cost = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name=_("Budget Cost"),
    )
    actual_cost = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name=_("Actual Cost"),
    )
    expected_response = models.FloatField(
        null=True, blank=True, verbose_name=_("Expected Response (%)")
    )
    number_sent = models.PositiveIntegerField(
        default=0, verbose_name=_("Number Sent in Campaign")
    )
    description = models.TextField(null=True, blank=True, verbose_name=_("Description"))
    parent_campaign = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="child_campaigns",
        verbose_name=_("Parent Campaign"),
    )

    leads_in_campaign = models.PositiveIntegerField(
        default=0, verbose_name=_("Leads in Campaign")
    )
    converted_leads_in_campaign = models.PositiveIntegerField(
        default=0, verbose_name=_("Converted Leads in Campaign")
    )
    contacts_in_campaign = models.PositiveIntegerField(
        default=0, verbose_name=_("Contacts in Campaign")
    )
    opportunities_in_campaign = models.PositiveIntegerField(
        default=0, verbose_name=_("Opportunities in Campaign")
    )
    won_opportunities_in_campaign = models.PositiveIntegerField(
        default=0, verbose_name=_("Won Opportunities in Campaign")
    )
    value_opportunities = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=0.00,
        verbose_name=_("Value Opportunities in Campaign"),
    )
    value_won_opportunities = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=0.00,
        verbose_name=_("Value Won Opportunities in Campaign"),
    )
    responses_in_campaign = models.PositiveIntegerField(
        default=0, verbose_name=_("Responses in Campaign")
    )

    OWNER_FIELDS = ["campaign_owner"]

    CURRENCY_FIELDS = [
        "expected_revenue",
        "budget_cost",
        "actual_cost",
        "value_opportunities",
        "value_won_opportunities",
    ]

    # Icons shown beside values on kanban and card views
    FIELD_ICONS = {
        "campaign_type": "fa-tag",
        "status": "fa-flag",
        "start_date": "fa-calendar-day",
        "end_date": "fa-calendar-check",
        "expected_revenue": "fa-money-bill-wave",
        "budget_cost": "fa-wallet",
        "campaign_name": "fa-bullhorn",
        "campaign_owner": "fa-user-tie",
        "actual_cost": "fa-wallet",
        "expected_response": "fa-percent",
        "number_sent": "fa-paper-plane",
        "description": "fa-align-left",
        "parent_campaign": "fa-sitemap",
        "leads_in_campaign": "fa-user-plus",
        "converted_leads_in_campaign": "fa-user-check",
        "contacts_in_campaign": "fa-address-book",
        "opportunities_in_campaign": "fa-briefcase",
        "won_opportunities_in_campaign": "fa-trophy",
        "value_opportunities": "fa-money-bill-wave",
        "value_won_opportunities": "fa-sack-dollar",
        "responses_in_campaign": "fa-comments",
    }

    def __str__(self):
        return f"{self.campaign_name}-{self.pk}"

    class Meta:
        """
        Meta class for Campaign model
        """

        verbose_name = _("Campaign")
        verbose_name_plural = _("Campaigns")

    def clean(self):
        """Validate that parent_campaign does not create a circular hierarchy."""
        if self.parent_campaign_id:
            ancestor = self.parent_campaign
            while ancestor is not None:
                if ancestor.pk == self.pk:
                    raise ValidationError(
                        {
                            "parent_campaign": _(
                                "Invalid parent campaign. This relationship would create a circular hierarchy."
                            )
                        }
                    )
                ancestor = ancestor.parent_campaign

    def save(self, *args, **kwargs):
        if self.parent_campaign_id:
            ancestor = self.parent_campaign
            visited = set()
            while ancestor is not None:
                if ancestor.pk in visited or ancestor.pk == self.pk:
                    raise ValidationError(
                        _(
                            "Invalid parent campaign. This relationship would create a circular hierarchy."
                        )
                    )
                visited.add(ancestor.pk)
                ancestor = ancestor.parent_campaign
        super().save(*args, **kwargs)

    def get_edit_campaign_url(self):
        """
        This method to get edit url
        """
        return reverse_lazy("campaigns:campaign_single_edit", kwargs={"pk": self.pk})

    def get_change_owner_url(self):
        """
        This method to get change owner url
        """
        return reverse_lazy("campaigns:campaign_change_owner", kwargs={"pk": self.pk})

    def get_delete_url(self):
        """
        This method to get delete url
        """
        return reverse_lazy("campaigns:campaign_delete", kwargs={"pk": self.pk})

    def get_delete_child_campaign_url(self):
        """
        This method to get  delete child campaign url
        """
        return reverse_lazy("campaigns:delete_child_campaign", kwargs={"pk": self.pk})

    def get_detail_view_url(self):
        """
        This method to get detail view url
        """

        return reverse_lazy("campaigns:campaign_detail_view", kwargs={"pk": self.pk})

    def get_detail_url(self):
        """Compatibility alias returning the canonical campaign detail URL."""
        return self.get_detail_view_url()

    def get_duplicate_url(self):
        """
        This method to get edit url
        """
        return reverse_lazy("campaigns:campaign_single_edit", kwargs={"pk": self.pk})

    def get_specific_member_edit_url(self, object_model=None, object_id=None):
        """
        Returns the edit URL for the CampaignMember linked to the given object_model and object_id.
        Falls back to request query parameters if not provided.
        """
        try:
            request = getattr(_thread_local, "request", None)
            if request:
                object_model = request.GET.get("model_name", "").lower()
                object_id = request.resolver_match.kwargs.get("pk")
            field_name = "lead"
            filter_kwargs = {
                "campaign": self,
                field_name: apps.get_model(
                    "leads", object_model.capitalize()
                ).objects.get(pk=object_id),
            }
            member = self.members.filter(**filter_kwargs).first()
            return member.get_edit_url()
        except (AttributeError, models.ObjectDoesNotExist, KeyError) as e:
            logger.error(e)
            return "#"

    def get_edit_contact_to_campaign_url_for_contact(self, contact=None):
        """
        Return the edit URL for the CampaignMember linking this campaign and a given contact.
        If contact is None, tries to retrieve from request context (pk).
        """
        ocr = None

        try:
            request = getattr(_thread_local, "request", None)
            if request and hasattr(request, "resolver_match"):
                object_id = request.resolver_match.kwargs.get("pk")
                if object_id:
                    model = apps.get_model("contacts", "Contact")
                    contact = model.objects.get(pk=object_id)
            if contact:
                ocr = self.members.get(contact=contact)

            return ocr.get_edit_contact_to_campaign_url() if ocr else None
        except (AttributeError, models.ObjectDoesNotExist, KeyError) as e:
            logger.error(e)
            return None

    def get_delete_contact_to_campaign_url_for_contact(self):
        """
        this method is to get related account delete url
        """

        contact = None
        ocr = None

        try:
            request = getattr(_thread_local, "request", None)
            if request and hasattr(request, "resolver_match"):
                object_id = request.resolver_match.kwargs.get("pk")
                if object_id:
                    model = apps.get_model("contacts", "Contact")
                    contact = model.objects.get(pk=object_id)
            if contact:
                ocr = self.members.get(contact=contact)

            return ocr.get_delete_contact_to_campaign_url() if ocr else None
        except (AttributeError, models.ObjectDoesNotExist, KeyError) as e:
            logger.error(e)
            return None

    def recalculate_metrics(self):
        """
        Recalculate all campaign metrics and update the fields.
        Useful for migrations or manual corrections.

        Only writes (and therefore only creates a history entry for) fields
        whose recalculated value actually differs from what's stored - a
        Decimal aggregate like Sum("amount") can come back at a different
        precision (e.g. 40199.1400000000) than the field's own decimal_places
        even when the underlying total hasn't changed, so values are quantized
        to each field's own decimal_places before comparing/assigning.
        """
        from decimal import Decimal

        from horilla.db.models import Sum

        opportunities = self.opportunities.all()
        won_opps_by_final = opportunities.filter(stage__stage_type="won")
        value_opps = opportunities.aggregate(total=Sum("amount"))["total"] or 0
        value_won_opps = won_opps_by_final.aggregate(total=Sum("amount"))["total"] or 0

        new_values = {
            "leads_in_campaign": self.members.filter(member_type="lead").count(),
            "converted_leads_in_campaign": self.members.filter(
                member_type="lead", lead__is_convert=True
            ).count(),
            "contacts_in_campaign": self.members.filter(member_type="contact").count(),
            "opportunities_in_campaign": opportunities.count(),
            "won_opportunities_in_campaign": won_opps_by_final.count(),
            "value_opportunities": value_opps,
            "value_won_opportunities": value_won_opps,
            "responses_in_campaign": self.members.filter(
                member_status="responded"
            ).count(),
        }

        changed_fields = []
        for field_name, new_value in new_values.items():
            field = self._meta.get_field(field_name)
            if isinstance(field, models.DecimalField):
                new_value = Decimal(new_value).quantize(
                    Decimal(1).scaleb(-field.decimal_places)
                )
            if getattr(self, field_name) == new_value:
                continue
            setattr(self, field_name, new_value)
            changed_fields.append(field_name)

        if changed_fields:
            self.save(update_fields=changed_fields)
