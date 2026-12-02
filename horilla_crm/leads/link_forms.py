"""Base form for linking converted leads to another record from that record's page.

Lives outside ``forms.py`` on purpose: custom fields are attached to the forms found
in an app's ``forms`` modules, and these are partial forms that must not get them.
The Contact and Opportunity forms live in their own apps and extend this one.
"""

# Third-party imports (Django)
from django import forms

# First party imports (Horilla)
from horilla.contrib.generics.forms import HorillaModelForm
from horilla.urls import reverse_lazy
from horilla.utils.translation import gettext_lazy as _

# Local imports
from horilla_crm.leads.models import Lead


class LinkLeadsFormBase(HorillaModelForm):
    """The converted leads that belong to the record; clear one to unlink it.

    ``leads`` is not a field of the record, so it is declared here. Subclasses
    (one per record type, in that record's app) set ``lead_field`` and ``Meta.model``.
    """

    lead_field = None

    leads = forms.ModelMultipleChoiceField(
        queryset=Lead.objects.filter(is_convert=True),
        required=False,
        label=_("Converted Leads"),
        help_text=_(
            "Show the activities, notes and emails of these converted leads on this "
            "record. The leads themselves are not changed. Remove a lead to unlink it."
        ),
        widget=forms.SelectMultiple(),
    )

    class Meta:
        """Meta class for the link leads forms"""

        model = Lead
        fields = []

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, request=request, **kwargs)
        # The generic form resets every widget's class while it builds, and only
        # restores the select2 class for fields that match a model field. This one
        # does not, so set the ajax select attributes after that.
        self.fields["leads"].widget.attrs.update(
            {
                "class": "select2-pagination w-full text-sm",
                "id": "id_leads",
                "data-url": str(reverse_lazy("leads:converted_lead_select2")),
                "data-placeholder": str(_("Search Converted Leads")),
            }
        )
        if self.is_bound:
            selected = Lead.objects.filter(
                pk__in=[v for v in self.data.getlist("leads") if str(v).isdigit()]
            )
        elif self.instance.pk:
            selected = Lead.objects.filter(**{self.lead_field: self.instance})
        else:
            selected = Lead.objects.none()
        # Only the chosen leads are listed up front; the rest load through ajax.
        self.fields["leads"].widget.choices = [
            (lead.pk, str(lead)) for lead in selected
        ]
        self.initial["leads"] = [lead.pk for lead in selected]
