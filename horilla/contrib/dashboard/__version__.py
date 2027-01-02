"""
Version and metadata for the horilla.contrib.dashboard app.

Contains the module's version string and descriptive metadata used in the
application registry and UI.
"""

# First party imports (Horilla)
from horilla.utils.translation import gettext_lazy as _

__version__ = "1.11.19"
__module_name__ = "Dashboards"
__release_date__ = ""
__description__ = _("Module for building and customizing interactive dashboards.")
__icon__ = "dashboard/assets/icons/icon6.svg"

__1_11_19__ = _(
    "A Not Equals condition with several values excludes each of "
    "them. A component with a date window opens the records it "
    "counted. This Week, Month and Year and Last 6 Months follow "
    "the user's calendar. A stacked chart or heatmap grouped by a "
    "user shows names and no longer repeats a series. Chart labels "
    "are translated. A dashboard page opens without first working "
    "out every KPI and chart."
)

__1_11_18__ = _(
    "Chart periods follow the user's calendar: the weeks, months, "
    "quarters and years of a Shamsi user are Shamsi periods, and the "
    "date labels of charts are written in the user's calendar. An "
    "invalid dashboard id shows an error on the component form instead "
    "of a server error."
)

__1_11_17__ = _(
    "The default home page is split into Admin, Manager and My dashboards, "
    "with a dashboard switch, a remembered choice, a layout saved per "
    "dashboard by component key, and scopes that say where each component "
    "appears. Custom components take optional AND and OR conditions, "
    "relative dates, date windows, date and number groupings, Top N and Row"
    " Limit, funnels that count every record that reached a stage, a "
    "Current User condition, number columns in tables, Divide By, and "
    "Gauge, Clustered Column, Multi Line and Stacked Target charts with a "
    "target from a provider or a Target Field. Modules add table columns, "
    "row actions and own records through register_table_extras. Home card "
    "links open the records the card counted, one broken component no "
    "longer takes the page down, and a missing dashboard answers with a "
    "message."
)

__1_11_16__ = _(
    "Components follow the dashboard's permissions and the own-record "
    "permissions, and folders show only what the user may view. Home tiles "
    "are limited to the records the user may view, by the rule of the list "
    "views, and home shows deal counts. Each component has a description "
    "under its title, and Is Default is explained. A component requires "
    "what it needs, with the required fields marked. A dashboard's toggles "
    "and favourite star update in place, and the drag handle and component "
    "menus sit below page overlays."
)

__1_11_15__ = _(
    "The home page is a short set of KPIs, charts and tables. Created and "
    "updated fields are offered when a component picks its fields."
)

__1_11_14__ = _(
    "Named date-range presets on the home and dashboard date filter. "
    "Table components load their columns when the type changes to table. "
    "Empty Leads charts on the home page keep their titles. A product "
    "tour walks through the Home page. Folder pages share one breadcrumb "
    "trail, and the sidebar uses hx_anchor."
)

__1_11_13__ = _(
    "Add a Get started guide on the home page, with steps contributed by "
    "each app. Skip For Now moves to the next step, the guide names the "
    "company, and its buttons use the default size. Search dashboard and "
    "folder pages. Enforce own-dashboard and own-component permissions. "
    "Delete follows the shared delete and delete-own rules. Dashboards are "
    "included in global search."
)

__1_11_12__ = _(
    "Build table pages, sorting and exports from one queryset that respects "
    "record visibility. Report components use the report's filters, a "
    "report Detail Table can be placed on a dashboard, and activities can "
    "be added as components."
)

__1_11_11__ = _(
    "Use the generic navbar on the dashboard detail page and the shared "
    "date-range filter on the home page."
)

__1_11_10__ = _("Hide Set to Default when the home layout already matches the default.")

__1_11_9__ = _(
    "Return the 403 page instead of crashing when a user cannot toggle the "
    "default dashboard. Offer custom fields in dashboard pickers, grouping "
    "and charts."
)

__1_11_8__ = _(
    "Fix chart container collapse and resize after HTMX swap. Refresh the "
    "sub-sidebar via hx-select-oob when switching main sections."
)

__1_11_7__ = _(
    "Require HTMX on fragment-only dashboard component endpoints. Close cross-tenant "
    "and privilege-escalation gaps in the Dashboard API."
)

__1_11_6__ = _(
    "Derive list column labels from model verbose_name; mark empty-state no_record_msg "
    "strings for translation; stop forcing form labels to title case; wrap remaining "
    "strings with gettext; add indexes on frequently filtered fields."
)

__1_11_5__ = _(
    "RTL-aware widget reordering on home and dashboard detail. Translate default "
    "KPI and chart titles."
)

__1_11_4__ = _(
    "Store relative referer URLs and fall back to full navigation from dashboard views. "
    "Use the theme primary color for the home dashboard record-count label."
)

__1_11_3__ = _(
    "Handle missing component safely when moving a widget to another dashboard."
)

__1_11_2__ = _(
    "Re-raise HttpNotFound with exception chaining in dashboard detail views to "
    "preserve context."
)

__1_11_1__ = _(
    "Removed redundant fields attributes superseded by form_class on dashboard action "
    "views, and added admin and component view docstrings for pylint compliance."
)

__1_10_1__ = _(
    "Dashboard forms aligned with HorillaModelForm layout: field_order and "
    'Meta.fields = "__all__" with Meta.exclude; component form __init__ unchanged.'
)

__1_10_0__ = _(
    "Release 1.10: dashboards ship under contrib with app label dashboard. "
    "Widget and KPI wiring aligned to short app labels across contrib modules "
    "so filters and lookups resolve consistently."
)

__1_5_0__ = _(
    "Extended dashboard generator to support multiple charts, multiple table "
    "widgets, and custom KPI functions. Added more KPI widgets and improved "
    "charts and reporting components for the dashboard."
)

__1_4_0__ = _(
    "Added configurable Y-axis metrics for charts reusing KPI options, plus new "
    "chart types: Area, Tree Map, Heat Map, Radar, Sankey, and Scatter."
)

__1_3_0__ = _(
    "Added advanced visualization capabilities including multi-series charts, "
    "improved stacked chart rendering, interactive chart previews in dashboard "
    "editor, and enhanced analytics widgets for deeper insights."
)

__1_2_0__ = _(
    "Migrated from Django AppConfig to Horilla AppLauncher and and replaced Django utilities"
    "with horilla.utils.decorators, horilla.utils.translation, and horilla.shortcuts where applicable."
)

__1_1_0__ = _(
    "Added drag and drop reordering from home page, date range filter,"
    "and set to default options for enhanced dashboard customization and data visualization."
)
