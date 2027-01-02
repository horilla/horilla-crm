"""
Version information for the field settings app.
"""

# First party imports (Horilla)
from horilla.utils.translation import gettext_lazy as _

__version__ = "1.0.8"
__module_name__ = "Field Management"
__release_date__ = ""
__description__ = _(
    "Configure fields on opted-in models: add custom fields, choose which "
    "fields are required or optional, and set which fields appear on a form "
    "and in what order, per company."
)
__icon__ = "field_management/assets/icons/field-requirement.svg"

__1_0_8__ = _(
    "List Fields opens again for a model with custom fields instead "
    "of returning a server error. Edit Details, on the desktop and "
    "on the phone, shows custom fields where the Details tab has "
    "them and leaves out those removed from it. Relative date "
    "filters on custom fields follow the user's calendar."
)

__1_0_7__ = _(
    "Custom field values are hidden from Roles and Permissions, because "
    "nothing can be granted on them."
)

__1_0_6__ = _(
    "Custom field columns are added to scheduled exports through the mail "
    "app's export provider. Custom fields can be used in the saved Group By"
    " fields, the import applies the company's field requirements, and "
    "status pills use the shared badge."
)

__1_0_5__ = _(
    "A Boolean custom field type is available, and custom field "
    "requirements are managed from Field Requirements. The list reloads and"
    " shows the success message after a custom field is deleted."
)

__1_0_4__ = _(
    "A new form layout opens in edit mode. An applied-filter chip shows "
    "the custom field's name. Navbars with no model skip applied-filter "
    "relabelling."
)

__1_0_3__ = _("List search covers field-management fields.")

__1_0_2__ = _(
    "The form layout Cancel button sits in the navbar. Custom-field "
    "conditions can use audit fields."
)

__1_0_1__ = _(
    "Offer this fiscal period, quarter and year on custom date and datetime "
    "filters, using the same bounds as model date fields."
)

__1_0_0__ = _(
    "Merge the Custom Fields, Field Requirements and Form Layouts apps into one "
    "Field Management app with a single Settings menu entry. Feature registry "
    "names are unchanged; existing installs are upgraded by migrate "
    "alone, keeping data and permissions. Full Width on form layouts and "
    "custom fields. Use custom fields in conditions, reports, dashboards, "
    "grouping, filters and import, including date comparisons. Skip custom "
    "layouts on partial forms that declare their own fields. Stop Kanban "
    "group settings from crashing when the app label is missing."
)
