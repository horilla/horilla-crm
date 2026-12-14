"""
Feature registration for Horilla Mail app.
"""

# First party imports (Horilla)
from horilla.registry.asset_registry import register_html
from horilla.registry.delivery import register_delivery_channel
from horilla.registry.feature import register_feature, register_model_for_feature

# Local imports
from .delivery import MailChannel

register_feature("mail_template", "mail_template_models")

# Automations can send through this app as "Send as Mail".
register_delivery_channel(MailChannel())

register_model_for_feature(
    app_label="mail",
    model_name="HorillaMail",
    features=["export_data"],
)

# Scheduled exports: Mail adds the Schedule button and the scheduled list to
# Core's Export page, so Core does not depend on Mail for this feature.
register_html(
    "inject_html/schedule_button.html",
    slot="export_actions",
    page="export",
)
register_html(
    "inject_html/schedule_section.html",
    slot="export_footer",
    page="export",
)
