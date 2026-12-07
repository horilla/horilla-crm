"""
Feature registration for Horilla Core app.
"""

# First party imports (Horilla)
from horilla.auth.models import User
from horilla.contrib.generics.related_fields import register_default_related_fields
from horilla.registry.asset_registry import register_html
from horilla.registry.feature import (
    register_feature,
    register_model_for_feature,
    register_models_for_feature,
    set_feature_options,
)

# Local imports
from .models import Company, Department, Role

register_html(
    "inject_html/rtl_assets.html",
    slot="head_end",
    priority=90,
)

register_html(
    "inject_html/rtl_assets.html",
    slot="head_end",
    priority=90,
    page="login",
)


register_models_for_feature(
    models=[
        Company,
        Department,
        Role,
        User,
    ],
    all=True,
    exclude=["dashboard_component", "report_choices"],
)

# Let users bulk import currencies (with their conversion rates) from the
# Currencies tab's actions menu.
register_model_for_feature(
    app_label="core",
    model_name="MultipleCurrency",
    features=["import_data"],
    # The default currency is changed with the Default Currency control, not by import.
    options={"import_data": {"exclude_fields": ["is_default"]}},
)

# Let users bulk import and export holidays and the team, customer and partner
# roles: from the Import and Export pages, and (for holidays) from the gear menu
# of the Holidays list.
register_models_for_feature(
    models=[
        ("core", "Holiday"),
        ("core", "TeamRole"),
        ("core", "CustomerRole"),
        ("core", "PartnerRole"),
    ],
    features=["import_data", "export_data"],
)

# What global search looks in and shows for each core model.
set_feature_options(
    "global_search",
    {
        "search_fields": ["name", "email", "website", "contact_number", "city"],
        "columns": ["name", "email", "website", "contact_number"],
    },
    model_class=Company,
)
set_feature_options(
    "global_search",
    {
        "search_fields": ["department_name", "description"],
        "columns": ["department_name", "description"],
    },
    model_class=Department,
)
set_feature_options(
    "global_search",
    {
        "search_fields": ["role_name", "parent_role__role_name", "description"],
        "columns": ["role_name", ("Parent Role", "parent_role"), "description"],
    },
    model_class=Role,
)
set_feature_options(
    "global_search",
    {
        "search_fields": [
            "username",
            "first_name",
            "last_name",
            "email",
            "contact_number",
            "department__department_name",
            "role__role_name",
        ],
        "columns": [
            "username",
            "first_name",
            "last_name",
            "email",
            "contact_number",
            ("Role", "role"),
        ],
    },
    model_class=User,
)


register_feature(
    "template_reverse",
    "template_reverse_models",
)

# Models registered for "delete_dependency" are ignored when a record is deleted:
# they are not listed as dependencies and are not offered for reassigning.
register_feature(
    "delete_dependency",
    "delete_dependency_models",
    auto_register_all=False,
)

register_models_for_feature(
    models=[
        ("core", "FieldPermission"),
        ("core", "DetailFieldVisibility"),
        ("core", "SplitViewFieldVisibility"),
        ("core", "QuickFilter"),
        ("core", "ImportHistory"),
        ("core", "FiscalYear"),
        ("core", "FiscalYearInstance"),
        ("core", "Quarter"),
        ("core", "Period"),
    ],
    features=["delete_dependency"],
)

# Related fields offered behind any relation to a user (owner, created by, ...)
# in reports, the filter panel and condition builders.
register_default_related_fields(
    "core",
    "horillauser",
    [
        "department",
        "role",
        "company",
    ],
)
