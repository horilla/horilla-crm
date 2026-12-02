"""Form for linking converted leads to a Contact from its page.

Not in ``forms.py`` on purpose: custom fields are attached to the forms found in an
app's ``forms`` modules, and this is a partial form that must not get them.
"""

# Local imports
from horilla_crm.contacts.models import Contact
from horilla_crm.leads.link_forms import LinkLeadsFormBase


class ContactLinkLeadsForm(LinkLeadsFormBase):
    """Link converted leads to a Contact."""

    lead_field = "converted_contact"

    class Meta(LinkLeadsFormBase.Meta):
        """Meta class for ContactLinkLeadsForm"""

        model = Contact
