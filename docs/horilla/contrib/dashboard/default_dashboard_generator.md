# Default dashboard generator guide (`horilla/contrib/dashboard/utils.py`)

## What this is
The "default dashboard" on home page is generated dynamically by:
- `DefaultDashboardGenerator` in `horilla/contrib/dashboard/utils.py`
- used from `horilla/contrib/dashboard/views/home.py`
It is **not** the same as user-created `Dashboard` model layouts.
When user has no explicit default dashboard selected, home page falls back to this generator output.
---
## Core flow
## 1) Home page decides fallback mode
`HomePageView.get()` in `horilla/contrib/dashboard/views/home.py`:
1. validates date range params
2. tries `Dashboard.get_default_dashboard(request.user)`
3. if none exists, calls `render_dynamic_default_dashboard()`
That path creates:
```python
generator = DefaultDashboardGenerator(
user,
user_company,
date_range=date_range,
date_from=date_from,
date_to=date_to,
)
```
Then collects:
- `kpi_data = generator.generate_kpi_data()`
- `chart_data = generator.generate_chart_data()`
- `table_data = generator.generate_table_data()`
---
## 2) Generator model registry source
`DefaultDashboardGenerator` reads models from:
```python
DefaultDashboardGenerator.extra_models
```
Each app can append model config dicts into this list.
This is the extension mechanism you mentioned: create app-level `dashboard.py` and append config there.
---
## 3) How app `dashboard.py` files are loaded automatically
Apps based on `AppLauncher` can auto-import modules in `apps.py`:
```python
auto_import_modules = ["registration", "signals", "menu", "dashboard"]
```
During app startup, `AppLauncher.ready()` calls `_auto_import_modules()` and imports:
```python
importlib.import_module(f"{self.name}.{module}")
```
So if your app includes `"dashboard"` in `auto_import_modules`, your `dashboard.py` runs at startup and can register configs.
---
## Required pattern to add a default dashboard component
## Step 1: Create `dashboard.py` inside your app
Example path:
- `your_app/dashboard.py`
## Step 2: Import generator and your model
```python
from horilla.contrib.dashboard.utils import DefaultDashboardGenerator
from .models import MyModel
```
## Step 3: Add chart/table helper functions (optional but recommended)
- `chart_func(generator, queryset, model_info)` -> returns chart dict or `None`
- `table_func(generator, model_info)` -> usually calls `generator.build_table_context(...)`
- `table_fields_func(model_class)` -> returns list of columns
## Step 4: Append model config
```python
DefaultDashboardGenerator.extra_models.append({...})
```
## Step 5: Ensure app auto-imports `dashboard`
In your app config:
```python
auto_import_modules = ["registration", "signals", "menu", "dashboard"]
```
Without this, your append code may never run.
---
## Config dictionary contract
Each appended entry generally uses:
- `model` (required): Django model class
- `name` (required): display name for KPI/table/chart titles
- `icon` / `color`: defaults for the KPI cards the registration builds (`color` is a key of `KPI_COLOR_STYLES`: `primary`, `secondary`, `success`/`green`, `warning`/`yellow`, `danger`/`red`, `blue`, `indigo`, `purple`, `teal`, `orange`, `gray`, `slate`; unknown names fall back to `primary`)
- `order` (optional, default `100`): `get_models()` sorts registrations by it (Pending Approvals, Pending Reviews and Upcoming Bookings use `0.1`, `0.2`, `0.3` so they come first)
- `kpi_func` (optional): callable or list of `(generator, model_info) -> dict | list[dict] | None`. Each dict needs `title` and `value`; optional `key`, `icon`, `color`/`color_style`, `url`, `section`, `type` (`count` | `decimal` | `text`, inferred from the value otherwise) and `scopes`. `include_kpi` was **removed**; KPIs come from `kpi_func` only
- `chart_func` (optional): callable or list of `(generator, queryset, model_info) -> dict | None`
- `table_func` (optional): callable or list of `(generator, model_info) -> dict | None`
- `table_fields_func` (optional): dynamic table column resolver `(model_class) -> [{"name", "verbose_name"}]`
- `chart_titles`, `chart_descriptions`, `chart_keys`, `table_keys` (optional lists, one entry per function): titles and descriptions for the empty-state card, and stable keys the saved layouts refer to (default `chart.<model_name>.<slug(title)>`, `table.<slug(title)>`, `kpi.<slug(title)>`)
- `always_chart` (optional): build the charts even when the user has no records of the model (charts that read targets, not records; the forecast registration uses it)
- `own_data` (optional): skip the model permission check for tables, because the functions only read what belongs to the user (pending approvals, bookings)
- `scopes` (optional): the home dashboards the registration is built for and the default for its components (see below)

Minimal example (KPI only):
```python
def my_item_kpis(generator, model_info):
    qs = generator.get_queryset(model_info["model"])
    return {"key": "kpi.my_items", "title": "My Items", "value": qs.count()}

DefaultDashboardGenerator.extra_models.append(
{
  "model": MyModel,
  "name": "My Items",
  "icon": "fa-cube",
  "color": "blue",
  "kpi_func": my_item_kpis,
}
)
```
---
## How permissions are enforced
Generator checks permissions per model:
- `view_<model>`
- `view_own_<model>`
My Dashboard (`scope == "my"`) skips this and reads `get_owned_queryset(user, model)`: only records the user owns, in the active company.

If user has only `view_own`:
- `get_queryset()` keeps only the primary keys returned by `get_viewable_queryset(user, model)`, the rule of the list views: with `view_<model>` every record of the company; with only `view_own_<model>` the user's own records, those of users under them in the role hierarchy, and records shared with them
- company scoping applied when model has `company` and the generator has a company (`get_active_company()`, the company the user switched to, not `user.company`)
- records waiting for approval or review are hidden (`hide_pending_records`), like the lists
So components only show data the user is allowed to view.
---
## Date range behavior
Supported ranges:
- `7`, `30`, `60`, `90`
- `custom` (`date_from` / `date_to`)
- `all` / clear values
Date range is applied through `apply_date_range_to_queryset(...)` using first date/datetime field detected by model.
Custom invalid date values are normalized/fallbacked by home view + utility validators.
---
## Real example from the CRM Leads app
Actual registration pattern (from `horilla_crm/leads/dashboard.py`):
```python
DefaultDashboardGenerator.extra_models.append(
{
  "model": Lead,
  "name": "Leads",
  "icon": "fa-user-plus",
  "color": "yellow",
  "chart_func": create_lead_charts,
  "table_func": lead_table_func,
  "table_fields_func": lead_table_fields,
}
)
```
What this gives:
- the leads KPI cards (from the registration's `kpi_func`)
- custom leads chart (from `create_lead_charts`)
- leads table block (from `lead_table_func`)
---
## End-to-end example: add component in your app
```python
# your_app/dashboard.py
from django.db.models import Count
from horilla.contrib.dashboard.utils import DefaultDashboardGenerator
from .models import Ticket
def create_ticket_charts(generator, queryset, model_info):
data = queryset.values("priority").annotate(count=Count("id")).order_by("-count")
if not data:
  return None
return {
  "title": "Tickets by Priority",
  "type": "pie",
  "data": {
      "labels": [row["priority"] or "Unknown" for row in data],
      "data": [row["count"] for row in data],
      "labelField": "Priority",
  },
}
def ticket_table_fields(model_class):
return [
  {"name": "title", "verbose_name": "Title"},
  {"name": "priority", "verbose_name": "Priority"},
  {"name": "status", "verbose_name": "Status"},
  {"name": "created_at", "verbose_name": "Created At"},
]
def ticket_table_func(generator, model_info):
return generator.build_table_context(
  model_info=model_info,
  title="Recent Tickets",
  filter_kwargs={},
  no_found_img="assets/img/not-found-list.svg",
  no_record_msg="No tickets found.",
  view_id="tickets_dashboard_list",
)
DefaultDashboardGenerator.extra_models.append(
{
  "model": Ticket,
  "name": "Tickets",
  "icon": "fa-ticket",
  "color": "blue",
  "chart_func": create_ticket_charts,
  "table_func": ticket_table_func,
  "table_fields_func": ticket_table_fields,
}
)
```
And in `your_app/apps.py`:
```python
auto_import_modules = ["registration", "signals", "menu", "dashboard"]
```
---
## Common mistakes (and fixes)
- **`dashboard.py` exists but nothing appears**
- Add `"dashboard"` in app `auto_import_modules`.
- **KPI missing but chart/table showing**
- Provide a `kpi_func`; `include_kpi` no longer exists.
- **No data visible**
- Check user has `view_*` or `view_own_*` permissions.
- Check `OWNER_FIELDS` is correct if relying on own-view permissions (it drives `get_viewable_queryset`).
- **Chart/table/KPI missing after an error**
- `_collect` catches the exception per registration and logs `Could not build the <kind> of <Model>` with the traceback; the registration is skipped, the rest of the page renders. Check server logs.
- **A component shows on Admin but not My**
- It has no `scopes`; default is `TEAM_SCOPES`. Add `scopes=SHARED_SCOPES`.
- **Wrong date filtering**
- Ensure model has a usable `DateField`/`DateTimeField`.
---
## Notes about ordering/layout
Generated blocks are later arranged in home view:
- `get_models()` sorts registrations by `order` (default 100), then by registration order
- `build_home_card_groups()` returns a `kpis` group (5 columns) with every KPI card, then one `cards` group (3 columns) where charts and tables flow in rows of two charts then one table; a group left without a card is dropped
- a user's saved layout (`DefaultHomeLayoutOrder`, one per scope) is applied on top by component key; unknown keys are ignored
So registration order in `extra_models` is not the only ordering influence.
---
## Summary
To add a component to the default dynamic dashboard:
1. create `dashboard.py` in your app,
2. append a config dict to `DefaultDashboardGenerator.extra_models`,
3. implement optional `chart_func` / `table_func` / `table_fields_func`,
4. ensure app config auto-imports `"dashboard"`.
This is the canonical extension mechanism used in the CRM apps (Leads, Opportunities, Contacts, Accounts, Campaigns).

---

## Home dashboards, scopes and where a component appears

The default home is built for one of three dashboards (`scopes.py`):

| Scope | Constant | Who may open it | Data |
|-------|----------|-----------------|------|
| `admin` | `SCOPE_ADMIN` | superuser, or anyone with `view_<model>` on a registered model | the whole company |
| `manager` | `SCOPE_MANAGER` | a user with only view-own permission who has subordinates (`len(get_allowed_user_ids(user)) > 1`) | the user and their team |
| `my` | `SCOPE_MY` | everyone | only records the user owns |

`get_dashboard_scopes(user)` returns `[admin, my]`, `[manager, my]` or `[my]`. `resolve_dashboard_scope(request, allowed)` picks the dashboard: `?dashboard=` when allowed (and remembers it in `DefaultHomeScopePreference`), else the remembered one while still allowed, else the first allowed; it returns `(scope, denied)` where `denied` is True when a dashboard was asked for that the user may not open. `get_scope_choices` builds the switch, keeping other query parameters (the date range) and dropping `dashboard`, `page`, `sort`, `direction`. `DefaultDashboardGenerator(user, company, ..., scope=None)`: with no scope it behaves as before (permissions only).

### Each component declares its own scopes (v1.20.0)

Previously My Dashboard took its components from one fixed list (`DefaultDashboardGenerator.my_components`) kept in the opportunities dashboard file. That attribute is **removed**. Now:

- `TEAM_SCOPES = ["admin", "manager"]` and `SHARED_SCOPES = ["admin", "manager", "my"]` (in `utils.py`).
- A component is shown on the dashboards in its own `scopes`: a `"scopes"` entry in the KPI dict, chart dict or table dict its function returns (`build_grouped_chart(..., scopes=)` and `build_table_context(..., scopes=)` set it for you). Without one it falls back to the registration's `scopes`, and then to `TEAM_SCOPES`. So **My, a personal page, shows only what is shared with it**.
- A registration `scopes` also decides whether the registration is built at all on a scope (`get_models()` drops registrations whose `scopes` exclude the current one). `["my"]` makes the whole registration My-only (pending approvals, bookings, My Win / Loss).
- `_shown_on_this_dashboard(item, model_info)` does the final filtering in `_collect`, using the internal key `component_scopes` (the empty-state card of a chart with no records is made without calling the chart, so it follows the registration's scopes).
- Every dashboard is laid out the same way (KPI cards, then two charts and a table per row).

Components shared with My today: Open Deals, Won Deals, New Leads, Overdue Tasks, Tasks Today, Target Progress, Today's Meetings, Tasks Due, Deals Closing and Open Tasks by Priority; Pending Approvals, Pending Reviews and Upcoming Bookings are My-only (`own_data`, orders `0.1` to `0.3`); My Win / Loss is a separate My-only registration of `Opportunity` (`order: 1.6`, `scopes: ["my"]`, `chart_keys: ["chart.my_win_loss"]`).

```python
from horilla.contrib.dashboard.utils import SHARED_SCOPES, DefaultDashboardGenerator

def ticket_kpis(generator, model_info):
    qs = generator.get_queryset(model_info["model"])
    return [{
        "key": "kpi.open_tickets",
        "scopes": SHARED_SCOPES,                 # Admin, Manager and My
        "title": "Open Tickets",
        "value": qs.filter(status="open").count(),
        "url": generator.list_url(model_info["model"], [("status", "exact", "open")]),
    }]
```

---

## Links that open the records a card counted (v1.20.0)

Build the link of a card, chart bar or table with `generator.list_url(model_class, conditions, extra_params=None)` instead of hand-written `urlencode` code.

`filtered_list_url(model_class, conditions, extra_params=None, any_of=None)` (module function) returns the list page URL with `section`, `apply_filter=true` and one `field`/`operator`/`value` triple per condition:

- `conditions`: `(field, operator, value)` rows, or `(field, "between", start, end)` for a range (`start_value`/`end_value` are matched to rows by position). Relative operators such as `("due_datetime", "today", "")` are valid.
- `any_of`: `(field, operator, value)` rows of which at least one must match, joined with OR and placed first; every ordinary condition after them must also match (`logic` params are added when there is more than one `any_of` row).
- `generator.list_url` fills `any_of` on My Dashboard with `(owner_field, "exact", user.pk)` for each of `get_owner_field_names(model_class)` (owner, assignees, participants...), so the link matches the owner-based count. Admin and Manager links carry no owner filter.
- The Activities filter returns each activity once (`distinct`), because filtering across owner, assignees and participants would otherwise repeat an activity once per match.

`stage_ids(model_class, stage_type)` returns the comma-separated ids of the stages of a type for a `stage` filter (moved into `dashboard/utils.py`, shared by the opportunities and forecast dashboards).

Other helpers:

| Helper | Purpose |
|--------|---------|
| `build_grouped_chart(queryset, field, title, chart_type, label, value_field=None, extra_params=None, limit=None, url_for=None, scopes=None)` | Home chart counting (or summing `value_field`) per group; `url_for(group_value) -> url` replaces the whole link (used by Open Tasks by Priority so each bar opens the open tasks of that priority); returns `None` when empty |
| `format_compact_number(value)` | `12477385.3` -> `12.48M`, `7190` -> `7.19K` |
| `hide_pending_records(queryset)` | leaves out records waiting for approval or review |
| `DefaultDashboardGenerator.build_table_from_queryset(model, qs, *, title, view_id, no_record_msg, table_fields, description=None, ..., actions=None, sortable=True)` | table context from any queryset (the pending approvals and review tables) |

## Resilience and company

- `generate_kpi_data`, `generate_chart_data` and `generate_table_data` all go through `_collect(kind, build, needs_permission)`: one failing registration is logged with its model and skipped. Charts are no longer cut to the first 8 registrations.
- `HomePageView`, the saved-layout helpers and `Dashboard.get_default_dashboard` use `get_active_company()`.
- The Get started guide is only added on the Admin scope.

## Summary of changes in v1.20.0 (week of 2026-12-07)

- `389990f8e`: `list_url` / `any_of`, `stage_ids`, `_collect`, `always_chart`, `get_active_company`; `include_kpi` removed.
- `e7fdab2ff`: per-component `scopes`, `TEAM_SCOPES` / `SHARED_SCOPES`, `my_components` removed, `url_for`, My Win / Loss.
- `f314ab076`: Tasks Today counts every task due today; Tasks Today / Meetings Today / Events Today links use the `today` filter; Commit Deals and Best Case Deals links drop the stage filter (those categories are only set on open deals); forecast target provider registered.
- Custom (non-home) component features are described in [conditions_and_groupings.md](conditions_and_groupings.md), [target_charts.md](target_charts.md) and [table_extras.md](table_extras.md).
