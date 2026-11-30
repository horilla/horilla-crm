"""Link a converted lead to the Contact and Opportunity it relates to."""

# Third-party imports (Django)
from django import forms
from django.contrib import messages

# First party imports (Horilla)
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.generics.forms import HorillaModelForm
from horilla.contrib.generics.views import HorillaSingleFormView
from horilla.contrib.generics.views.details import check_record_access
from horilla.shortcuts import get_object_or_404, render
from horilla.urls import reverse_lazy
from horilla.utils import timezone
from horilla.utils.decorators import htmx_required, method_decorator
from horilla.utils.functional import cached_property
from horilla.utils.translation import gettext_lazy as _
from horilla.web import ScriptResponse

# Local imports
from horilla_crm.contacts.models import Contact
from horilla_crm.leads.models import Lead
from horilla_crm.opportunities.models import Opportunity


class LeadLinkRecordsForm(HorillaModelForm):
    """Pick the Contact and Opportunity a converted lead belongs to; both are required.

    The fields are named after ``Lead.converted_contact`` / ``converted_opportunity``
    (not editable, so declared here rather than in ``Meta.fields``) so the generic
    form gives them the usual ajax select boxes. Defined next to its view, not in
    ``forms.py``, so custom fields are not attached to this partial form.
    """

    converted_contact = forms.ModelChoiceField(
        queryset=Contact.objects.all(),
        required=True,
        label=_("Contact"),
        help_text=_(
            "The lead's activities, notes and emails will also show on this contact."
        ),
    )
    converted_opportunity = forms.ModelChoiceField(
        queryset=Opportunity.objects.all(),
        required=True,
        label=_("Opportunity"),
        help_text=_(
            "The lead's activities, notes and emails will also show on this opportunity."
        ),
    )

    class Meta:
        """Meta class for LeadLinkRecordsForm"""

        model = Lead
        fields = []

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, request=request, **kwargs)
        self.user = getattr(request, "user", None)
        for name in ("converted_contact", "converted_opportunity"):
            self.initial.setdefault(name, getattr(self.instance, name, None))

    def clean(self):
        """Check that the user may see the selected records."""
        cleaned = super().clean()
        for field_name in ("converted_contact", "converted_opportunity"):
            record = cleaned.get(field_name)
            if record is not None and not check_record_access(self.user, record):
                self.add_error(field_name, _("You do not have access to this record."))
        return cleaned


@method_decorator(htmx_required, name="dispatch")
class LeadLinkRecordsView(LoginRequiredMixin, HorillaSingleFormView):
    """
    Modal to connect a converted lead with existing records, for leads that were
    converted before links were stored or outside the Convert button.

    Only the link fields change; the lead itself stays read-only.
    """

    model = Lead
    # Listing ``fields`` without a ``form_class`` marks this as a partial form, so
    # it gets no Default Form / Custom Layout tabs (like Change Owner). The form
    # itself comes from get_form_class, as the link fields are not editable.
    fields = ["converted_contact", "converted_opportunity"]
    full_width_fields = ["converted_contact", "converted_opportunity"]
    modal_height = False
    form_title = _("Link Records")
    # Access is checked in dispatch: convert permission, not change permission.
    skip_permission_check = True

    def get_form_class(self):
        """Return the link records form."""
        return LeadLinkRecordsForm

    @cached_property
    def form_url(self):
        """Form URL for the link records dialog"""
        return reverse_lazy("leads:lead_link_records", kwargs={"pk": self.kwargs["pk"]})

    def dispatch(self, request, *args, **kwargs):
        """Load the lead; only a converted lead can be linked, by users who may convert it."""
        self.lead = get_object_or_404(Lead, pk=kwargs["pk"])
        user = request.user
        if not user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        if not (
            user.has_perm("leads.convert_lead")
            or (
                self.lead.lead_owner_id == user.pk
                and user.has_perm("leads.convert_own_lead")
            )
        ):
            return render(request, "403.html")
        if not self.lead.is_convert:
            messages.error(
                request,
                _("Convert the lead first, or pick existing records when converting."),
            )
            return ScriptResponse(reload=True, msgs=True, close=True)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        """Store the links without touching the (locked) lead's other fields."""
        data = form.cleaned_data
        Lead.objects.filter(pk=self.lead.pk).update(
            converted_contact=data["converted_contact"],
            converted_opportunity=data["converted_opportunity"],
            converted_at=self.lead.converted_at or timezone.now(),
        )
        messages.success(self.request, _("Lead linked."))
        return ScriptResponse(reload=True, msgs=True, close=True)
