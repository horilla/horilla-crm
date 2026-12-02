"""Form for linking converted leads to a Opportunity from its page.

Not in ``forms.py`` on purpose: custom fields are attached to the forms found in an
app's ``forms`` modules, and this is a partial form that must not get them.
"""

from horilla_crm.leads.link_forms import LinkLeadsFormBase

# Local imports
from horilla_crm.opportunities.models import Opportunity


class OpportunityLinkLeadsForm(LinkLeadsFormBase):
    """Link converted leads to a Opportunity."""

    lead_field = "converted_opportunity"

    class Meta(LinkLeadsFormBase.Meta):
        """Meta class for OpportunityLinkLeadsForm"""

        model = Opportunity
