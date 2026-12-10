"""App configuration for the opportunities module."""

# First party imports (Horilla)
from horilla.apps import AppLauncher
from horilla.utils.translation import gettext_lazy as _


class OpportunitiesConfig(AppLauncher):
    """Opportunities App Configuration"""

    default = True

    default_auto_field = "django.db.models.BigAutoField"
    name = "horilla_crm.opportunities"
    verbose_name = _("Opportunities")

    url_prefix = "crm/opportunities/"
    url_module = "horilla_crm.opportunities.urls"
    url_namespace = "opportunities"

    auto_import_modules = [
        "registration",
        "signals",
        "menu",
        "dashboard",
        "onboarding",
        "tour",
    ]

    demo_data = [
        {
            "files": [
                (8, "load_data/opportunity_stage.json"),
                (12, "load_data/opportunity.json"),
            ],
            "order": 3,
            "options": [100, 250, 500, 1000],
            "default": 250,
        },
        {
            # Contacts on each deal and the revenue credit split between reps,
            # so the joined and salesperson reports have rows. They load after
            # the opportunities, contacts and users they point at.
            "files": [
                (37, "load_data/opportunity_contact_role.json"),
            ],
            "key": "opportunity_contact_roles",
            "order": 8,
            "configurable": False,
            "prepare": "horilla_crm.opportunities.demo.prepare_contact_roles",
        },
        {
            "files": [
                (38, "load_data/opportunity_split.json"),
            ],
            "key": "opportunity_splits",
            "order": 8,
            "configurable": False,
            "prepare": "horilla_crm.opportunities.demo.prepare_splits",
        },
        {
            # Twelve months of deal history for the historical trend reports,
            # worked out from the loaded opportunities (the file itself is empty).
            "files": [
                (41, "load_data/opportunity_history.json"),
            ],
            "key": "opportunity_history",
            "order": 9,
            "configurable": False,
            "prepare": "horilla_crm.opportunities.demo.generate_opportunity_history",
        },
        {
            "files": [
                (27, "load_data/big_deal_alert.json"),
            ],
            "order": 7,
            "configurable": False,
        },
    ]

    report_files = [
        "report_data/reports.json",
    ]

    def get_api_paths(self):
        """
        Return API path configurations for this app.

        Returns:
            list: List of dictionaries containing path configuration
        """
        return [
            {
                "pattern": "crm/opportunities/",
                "view_or_include": "horilla_crm.opportunities.api.urls",
                "name": "horilla_crm_opportunities_api",
                "namespace": "horilla_crm_opportunities",
            }
        ]
