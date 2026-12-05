"""
Feature registration for Horilla Dashboard app.
"""

# First party imports (Horilla)
from horilla.contrib.dashboard.funnel import stage_reach_counts
from horilla.contrib.reports.utils import register_default_report_funnel
from horilla.registry.feature import (
    register_feature,
    register_model_for_feature,
    register_models_for_feature,
)

register_feature("dashboard_component", "dashboard_component_models")

# A funnel chart in a report on any stage field counts the records that reached
# each stage, the same as the dashboard funnels.
register_default_report_funnel(stage_reach_counts)

register_model_for_feature(
    app_label="dashboard",
    model_name="DashboardFolder",
    features=["global_search"],
    options={
        "global_search": {
            "search_fields": [
                "name",
                "description",
                "parent_folder__name",
            ],
            "columns": ["name", "description", ("Parent Folder", "parent_folder")],
        }
    },
)

register_model_for_feature(
    app_label="dashboard",
    model_name="Dashboard",
    features=["global_search"],
    options={
        "global_search": {
            "search_fields": [
                "name",
                "description",
                "folder__name",
                "dashboard_owner__first_name",
                "dashboard_owner__last_name",
            ],
            "columns": [
                "name",
                "description",
                ("Folder", "folder"),
                ("Owner", "dashboard_owner"),
            ],
        }
    },
)

# Personal preferences/logs: ignored in the delete dependency dialog.
register_models_for_feature(
    models=[
        ("dashboard", "DefaultHomeLayoutOrder"),
        ("dashboard", "DefaultHomeScopePreference"),
        ("dashboard", "OnboardingState"),
    ],
    features=["delete_dependency"],
)
