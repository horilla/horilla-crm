"""
Feature registration for Horilla Activity app, Such as import, export,
global search, and other pluggable capabilities.
"""

# First party imports (Horilla)
from horilla.registry.feature import register_feature, register_model_for_feature

# Selective: a model joins by listing "activity_related_models" in its own
# registration (only records whose detail page lists activities should).
register_feature("activity_related", "activity_related_models", auto_register_all=False)

register_model_for_feature(
    app_label="activity",
    model_name="Activity",
    features=[
        "global_search",
        "automation",
        "mail_template",
        "export_data",
        "import_data",
        "notification_template",
        "report_choices",
        "dashboard_component",
    ],
    options={
        # Set by the app, not typed in: the call length is worked out from
        # call_duration_display on save, the rest come from the meeting integrations.
        "import_data": {
            "exclude_fields": [
                "call_duration_seconds",
                "google_event_id",
                "meeting_url",
                "external_participants",
            ]
        },
        "global_search": {
            "search_fields": [
                "subject",
                "title",
                "description",
                "activity_type",
                "status",
                "location",
                "owner__first_name",
                "owner__last_name",
            ],
            "columns": [
                "subject",
                "title",
                "activity_type",
                "status",
                ("Owner", "owner"),
            ],
        },
    },
)
