# Horilla Dashboard app — deep dive (`horilla.contrib.dashboard`)

## What this app does

- **Folders** and **dashboards** owned by users, scoped by **company** (`HorillaCoreModel`).
- **DashboardComponent** rows — KPI, chart, or table tiles; optional FK to a saved **`Report`** from `horilla.contrib.reports`.
- **ComponentCriteria** — per-component filter rows (operators align with `OPERATOR_CHOICES` from `horilla.utils.choices`).
- **DefaultHomeLayoutOrder** — lightweight ordering model for the home shell layout.
- **OnboardingState** — whether the home page **Get started** guide is dismissed, kept per company (see [Get started guide](#get-started-guide-home-page)).
- **Home** views compose dashboards or fall back to dynamic KPI/chart/table generation (see [default_dashboard_generator.md](default_dashboard_generator.md) for the generator that lives alongside dashboard views in this codebase).
- **`DashboardDetailView`** draws the page's frame and its tables. Each KPI and chart card asks for its own content (`component_chart`), so the page does not work them out.
- **REST API** at `/dashboard/`.

---

## App startup (`apps.py`)

`DashboardConfig`:

| Setting | Value |
|---------|--------|
| `url_prefix` | `dashboard/` |
| `url_namespace` | `dashboard` |
| `auto_import_modules` | `registration`, `signals`, `menu` |
| API | `/dashboard/` → `horilla.contrib.dashboard.api.urls` |

Apps that contribute **default home** tiles add `"dashboard"` to their own `auto_import_modules` and ship a `dashboard.py` that appends to `DefaultDashboardGenerator.extra_models` (see generator guide).

Apps that contribute **Get started** steps add `"onboarding"` to their own `auto_import_modules` and ship an `onboarding.py` (see [onboarding registry](../../registry/onboarding.md)).

---

## Models (`models.py`)

### `DashboardFolder`

- **`folder_owner`** — `OWNER_FIELDS = ["folder_owner"]`.
- **`parent_folder`** self-FK for tree structure.
- **`favourited_by`** M2M.
- **`actions` / `actions_detail`** — render custom HTMX action partials.

### `Dashboard`

- **`dashboard_owner`**, **`OWNER_FIELDS = ["dashboard_owner"]`**.
- **`folder`** optional FK.
- **`is_default`** — `save()` clears other defaults for same **user + company** so only one default dashboard exists.
- **`get_default_dashboard(user)`** classmethod returns the active default for shell routing.
- **Favourites** M2M mirroring folders.

### `DashboardComponent`

- **`dashboard`** FK (cascade).
- **`description`** — optional (`blank=True, null=True`) short text shown under the component's title on the dashboard page and when the dashboard is used as home. KPI tiles don't show it, and the component form hides the field for them.
- **`component_type`** — `chart` | `table_data` | `kpi`.
- **`reports`** optional FK to **`Report`** — when set, chart/table can reuse saved report definition.
- **`module`** — `HorillaContentType` limited by **`dashboard_component_models`** for ad-hoc components not tied to a `Report`.
- Metric and grouping fields (`metric_type`, `grouping_field`, `secondary_grouping`, `y_axis_metric_type`, `columns`, …).
- **`chart_type`** — `CHART_TYPES` now also holds the four target charts `gauge`, `clustered_column`, `multi_line` and `stacked_target` (see [target_charts.md](target_charts.md)).
- **`grouping_field`** is more than a field name: on a chart it can be `<date field>:<week|month|quarter|year>` or `<number field>:range`, and a table stores its default order in it as `<field>:<asc|desc>` (see [conditions_and_groupings.md](conditions_and_groupings.md)).
- **`row_limit`** — `PositiveIntegerField`, `MinValueValidator(1)`, optional. On a table it keeps the first N rows of the current order; on a chart ("Top N") it keeps the N groups with the highest value, biggest first.
- **`divide_by`** — `ForeignKey("self", SET_NULL, null, related_name="divisor_of")`. For column, bar, line and area charts: each group's value is divided by the same group's value in another chart of the same dashboard.
- **`target_metric`** — `CharField(100)`, optional, labelled "Target Field". A metric key such as `sum__budget_cost`; the target of a target chart is that aggregate over the same (condition-filtered) records.
- **`component_owner`** + **`OWNER_FIELDS`**.
- Marked `@permission_exempt_model`: a component has no add/change/delete permissions of its own and follows the permissions of its dashboard (see [Permissions](#permissions)).

### `ComponentCriteria`

- Child rows describing the filter lines of a component (FK `component`, `related_name="conditions"`), read in `("sequence", "pk")` order.
- **`operator`** — choices are `OPERATOR_CHOICES` plus `RELATIVE_DATE_OPERATOR_CHOICES` (Today, Yesterday, This Week/Month/Year, three fiscal periods, and the date windows Next 7 Days, Next 30 Days, Last 7 Days, Last 30 Days, Last 6 Months, In the Past, Up to Next 7 Days).
- **`logical_operator`** — `and` (default) or `or`, `max_length=3`: how this row joins the ones before it, left to right; the first row's value is ignored.
- **`value`** may hold the Current User marker `__me__` for a user field. See [conditions_and_groupings.md](conditions_and_groupings.md).

### `DefaultHomeLayoutOrder`

- Plain `models.Model` (not `HorillaCoreModel`) for ordering keys on default home (see model fields). Fields: `user`, `dashboard` (null for the default home), `scope` (`admin`, `manager` or `my`; empty for a custom dashboard) and `order` (JSON). One row per `(user, dashboard, scope)`, and one per `(user, scope)` when `dashboard` is null.

### `DefaultHomeScopePreference`

- Plain `models.Model`: `user` (`OneToOneField`) and `scope`, the home dashboard the user last switched to (`resolve_dashboard_scope` in `scopes.py`).

### `OnboardingState`

- Plain `models.Model`: `company` (`OneToOneField` to `core.Company`, `related_name="onboarding_state"`), `is_hidden` (default `False`), `updated_at`. **One row per company**, created the first time a superuser dismisses the guide; no row means the guide is shown.
- There is no `user` field: the choice belongs to the company, so one superuser dismissing the guide dismisses it for that company's other superusers, and never for another company.
- `OnboardingState.is_hidden_for(company)` and `OnboardingState.set_hidden(company, hidden)`.
- Registered in `registration.py` for the `delete_dependency` feature.

---

## Forms (`forms.py`)

### `DashboardForm` (`HorillaModelForm`)

- **`field_order`**: `name`, `description`, `folder`, `is_default`, `dashboard_owner`
- **`Meta.fields = "__all__"`**, **`Meta.exclude = ["favourited_by"]`**
- **`__init__`**: limits `folder` queryset by owner (unchanged)

### `DashboardCreateForm` (`HorillaModelForm`)

- **`field_order`**: `name`, `description`, `component_type`, `chart_type`, `module`, grouping/metric/column fields, then `icon`, `dashboard`, `sequence`, `component_owner`, `reports`
- **`Meta.fields = "__all__"`** — no extra `exclude`; chart/KPI/table fields are hidden at runtime in **`__init__`** by `component_type`
- **View**: `DashboardComponentFormView` sets **`hidden_fields`** for `dashboard`, `sequence`, `component_owner`, `reports`, `company`, etc.
- **Conditions**: `ComponentCriteria` via `condition_fields` on the view
- Changing **component type** to table loads that module's table columns into the form

Required fields: the form marks `module` required, `grouping_field` for a chart, `secondary_grouping` for the chart types in `TWO_GROUP_CHART_TYPES` (stacked vertical/horizontal, radar, heatmap, sankey) and `columns` for a table (`_require_fields_for_component_type()`, which runs last and skips hidden fields). **Conditions are optional**: with none, the component counts every record the user can see (the old "At least one condition is required." message is gone). Condition errors are kept in `condition_errors` and shown beside the rows, the rest in `other_non_field_errors`, and `error_summary_count` counts failing fields plus the conditions. KPIs need neither a grouping nor columns.

Field visibility by type (all in `__init__`; hidden fields are also cleared on GET):

| Field | Shown for |
|-------|-----------|
| `chart_type`, `y_axis_metric_type` | chart |
| `secondary_grouping` | `TWO_GROUP_CHART_TYPES` |
| `target_metric` | `TARGET_CHART_TYPES` (`gauge`, `clustered_column`, `multi_line`, `stacked_target`) |
| `divide_by` | `RATIO_CHART_TYPES` = `column`, `bar`, `line`, `area`; its queryset is the other chart components of the same dashboard, minus the component being edited |
| `grouping_field` | chart (hidden for `gauge`: one dial, nothing to group by) and table (relabelled **Sort By**, choices from `get_sort_choices`) |
| `row_limit` | chart (relabelled **Top N**) and table |
| `columns` | table |
| `icon`, `metric_type` | KPI |

Extra validation: `clean()` calls `_accept_extra_condition_fields()` (extra condition fields such as `lead_status__probability` pass the generic "not one of the available fields" check), `_accept_date_windows()` (the generic "Value is required" error is dropped for rows whose operator is in `NO_VALUE_CONDITION_OPERATORS`, i.e. the date windows) and `_require_target()` (a target chart on a module without a target provider and with no Target Field fails with "Pick a target field: this module has no targets of its own"). The condition rows post to `dashboard:get_condition_value_widget` (`_use_dashboard_widget_view`). A module is offered to a user who has `view_` or `view_own_` permission **or** whose model registered `own_records` through [`register_table_extras`](table_extras.md) (`has_own_records`). The template sets `novalidate`, marks required labels with an asterisk and lists the errors as links to each field.

Table column choices come from `get_column_choices(model)`: the groupable fields, the model's **number fields** (amount, revenue; charts still never group by plain numbers) and the extra columns a module registered with [`register_table_extras`](table_extras.md), plus `get_extra_choices(model, "detail")`. They go through `filter_company_column()` (`field_choice_helpers.py`), which drops the Company columns unless `show_all_companies` is on in the session, as the list views do; a Company column already saved or sent in `columns` stays selectable. `ColumnFieldChoicesView` uses the same helper.

Core audit fields are auto-excluded via **`HORILLA_FORM_EXCLUDE`**; do not duplicate them in `Meta.exclude`.

---

## Views and templates

- **Home** — one template, `home/home.html`, serves both the dynamic default home (`is_default_home=True`) and a dashboard used as home; `default_home.html` no longer exists. The shipped tiles come from each app's `dashboard.py` (`kpi_func`, charts, and tables on `DefaultDashboardGenerator.extra_models`): Open Deals and Won Deals (counts), Overdue Tasks, Meetings Today, New Leads, the stage funnel, won revenue by month, deals closing soon, open tasks, and tasks due this week. The date range control is the shared `components/date_range_filter.html`, with named presets (Created Today, Created Yesterday, Created This Week, Created This Month), a custom range, and All Time. Start Date and End Date use `id_date_from` and `id_date_to`. An empty chart on the home page still shows its title. "Set to Default" only shows for a layout that differs from the template default (KPIs by index, then two charts per table); saving an order equal to the default deletes the stored `DefaultHomeLayoutOrder`, and the save response returns `is_custom`.
- **Home dashboards (scopes)** — the default home is built for one of three scopes (Admin, Manager, My); each registered component says where it appears. See [default_dashboard_generator.md](default_dashboard_generator.md#home-dashboards-scopes-and-where-a-component-appears). The Get started guide is only added to the context on the Admin scope (`views/home.py`).
- **Get started guide** — included in the default home only (`home/onboarding.html`); see below.
- **Home tiles** — `DefaultDashboardGenerator.get_queryset()` filters each model to the primary keys returned by `get_viewable_queryset(user, model)`, the rule the list views use: the view permission gives every record of the active company, the view-own permission gives the user's own records, those of users under them in the role hierarchy and records shared with them, and neither gives none. The tile numbers match the list the tile opens.
- **Dashboard detail** — `dashboard_detail_view.html` uses the generic navbar (`dashboard_detail_nav_actions.html`). Other partials live under `templates/` / `templates/home/`.
- **Folder detail** — navigates mixed lists of child folders + dashboards (`get_detail_view_url` on folder model points at `dashboard:dashboard_folder_detail_list`). It lists only the folders and dashboards the user may view (all or own), sets `action_method` per row, and shows the Actions column only when some row has an action. The folder pages also render `{% breadcrumb_nav breadcrumbs %}`.
- **List sidebar** — `dashboard_list_view.html`, `dashboard_folder_detail.html`, `favourite_folder.html`, and `favourite_dashboard.html` include `partials/dashboard_sidebar.html`. Pass `active` as `all_dashboards`, `all_folders`, `folders`, or `dashboards`. The include marks that link with `{% hx_anchor %}` `variant="submenu"`.

### Dashboard action views (`views/dashboard_actions.py`)

Five focused views handle state mutations for dashboards.

| View | Base | URL pattern | Behavior |
|------|------|-------------|----------|
| `DashboardDefaultToggleView` | `View` | POST | Flips `is_default` and saves; `Dashboard.save()` clears the other defaults for the same user+company pair. Needs `change_dashboard`, or `change_own_dashboard` on the user's own dashboard |
| `DashboardFavoriteToggleView` | `View` | POST (GET → 403) | Adds or removes the current user from `Dashboard.favourited_by` M2M (needs the same change permission as above) |
| `DashboardCreateFormView` | `HorillaSingleFormView` | GET+POST | Create/update `Dashboard`. Initial `company` is `get_active_company()` |
| `DashboardDeleteView` | `HorillaSingleDeleteView` | POST | Deletes dashboard and redirects |
| `ResetDashboardLayoutOrderView` | `View` | POST | Deletes the current user's `DefaultHomeLayoutOrder` for that dashboard. Needs `change_dashboard` or `change_own_dashboard` (either, not both) |

**Default toggle logic** — `DashboardDefaultToggleView` saves through `Dashboard.save()`, which already clears any other default, so only one default dashboard exists per user per company. It returns only that row's switch (`is_default_col()`) plus a script that clicks `#reloadMessagesButton` to show the messages; the other Default switches in the list clear in the browser.

**Favorite toggle** — responds only to POST (returns HTTP 403 for GET). Checks M2M membership before deciding add vs. remove, and answers with an empty response; the star (`text-primary-600`) is switched in the browser after a successful request. `DashboardFolderFavoriteView` works the same way and needs `change_dashboardfolder`, or `change_own_dashboardfolder` with ownership.

**Reload** — the create/delete views still return a response containing `<script>$('#reloadButton').click();</script>` to refresh the list.

**Reset layout and missing dashboards** — `ResetDashboardLayoutOrderView` queues the result with `messages.success` ("Dashboard layout reset to default order.") or `messages.error`, then returns `ScriptResponse(reload=True)`, so the message shows **after the page reloads** instead of being lost with the swapped fragment. A failure is logged (`logger.exception`) and answered with the plain "Could not reset the dashboard layout." text, not the raw exception. A dashboard that no longer exists (reset, default toggle, favourite toggle) answers with an error message ("%(model)s matching query does not exist." for reset, "This dashboard no longer exists." for the toggles) and a reload, not a 404. `DashboardFavoriteToggleView` also refuses a user who fails `user_can_change_dashboard` (message plus reload).

**Active company** — the home page, its saved layout (`_get_default_home_layout`), `Dashboard.get_default_dashboard`, and the dashboards created from a report or chart view (`ReportToDashboardForm`, `ChartViewToDashboardForm`) use `get_active_company()` instead of `user.company`, so they follow the company the user switched to.

---

## Permissions

Components have no permissions of their own; they follow their dashboard. Helpers in `dashboard/utils.py`:

| Helper | Rule |
|--------|------|
| `user_can_add_component(user, dashboard)` | `add_dashboard`, or `add_own_dashboard` on a dashboard the user owns (replaces `Dashboard.can_add_component`) |
| `user_can_change_dashboard(user, dashboard)` | `change_dashboard`, or `change_own_dashboard` on own dashboard; also covers editing and moving a component |
| `user_can_delete_dashboard(user, dashboard)` | `delete_dashboard`, or `delete_own_dashboard` on own dashboard; also covers deleting a component |

Permission lists: `DASHBOARD_ACTION_PERMS` and `DASHBOARD_FOLDER_ACTION_PERMS` (the change/delete permissions, global and own, of the dashboard and the folder) decide whether the list views show the Actions column (`action_method` uses `has_any_perms`); each button is still checked per row with ownership. `DASHBOARD_COMPONENT_FORM_PERMS` (add or change dashboard, global or own) opens the field choice views and `ChartPreviewView` that feed the component form.

Component views (`views/component.py`): `DashboardComponentFormView`, `AddToDashboardForm` and `ReportToDashboardForm` check through the form's `has_permission` (creating needs the right to add to every requested dashboard; editing needs the right to change the component's dashboard). `ChartViewToDashboardForm`, `ReorderComponentsView` and `ComponentDeleteView` check the dashboard involved, and the target dashboard on save. Adding a report or chart view to a dashboard changes the dashboard, so `user_can_add_report_to_dashboard(user)` takes only the user and needs a dashboard change permission (global or own). The chart card passes its dashboard as `instance`, so the card menu shows Edit and Delete by the dashboard's permissions and ownership.

---

## Get started guide (home page)

A stepper banner at the top of the default home that walks a new company through its setup. The steps come from [the onboarding registry](../../registry/onboarding.md); this app decides what to show.

### Who sees it

- **Superusers only** (`user.is_superuser`). This includes users added on **Settings → Roles and Permissions → Super Users**, not only the account created at install. Everyone else gets no guide, and the toggle endpoint answers **403** for them.
- It follows the **active company** (company switcher aware). A user with no company gets no guide.
- A step the user lacks the `permission` for is hidden and not counted.
- When every visible step is done the guide is not rendered at all (nothing is stored); it comes back if a step becomes undone, because completion is computed on every render and never saved.

### What it shows

| Part | Content |
|------|---------|
| Header | "Get started with `<company name>`", "`N` of `M` steps done", a progress bar with the percentage, and an **X** (dismiss) button |
| Stepper | One circle per step with a connector line: a red check for done, a ring with a dot for the next step, a number for the rest. Each one links to the step's page. It scrolls sideways on narrow screens |
| Next-step card | "NEXT STEP · `n` OF `M`", the step's `headline` and `description`, **Skip For Now** and **Set Up Now →** |

### Dismiss, show again and skip

| Action | Effect |
|--------|--------|
| **X** | Posts to `dashboard:onboarding_hide`; the banner is removed for the active company |
| **⚡ Show Setup Guide (6/7)** | A small link at the right end of the "Get started by creating your first dashboard…" intro line, shown only while the guide is dismissed. It posts to `dashboard:onboarding_show` and the banner returns |
| **Skip For Now** | Posts to `dashboard:onboarding_skip`; that step leaves the next-step card and the next unfinished step is shown. The stepper keeps every step. Kept in the session, per company |

All of them swap in place with HTMX (no page reload). Dismissing in one company never changes another company.

### Code map

| Piece | Where |
|-------|-------|
| Builder | `horilla/registry/onboarding.py`: `build_onboarding(user, company, skipped)` returns the view-model (`steps`, `total`, `done_count`, `percent`, `next_step`) or `None`. Each step dict has `number`, `title`, `headline`, `description`, `icon`, `url`, `done`, `is_next` |
| Context | `dashboard/get_started.py`: the session helpers for skipped steps, and `get_onboarding_context(request)`, which adds whether the guide is hidden |
| Home view | `HomePageView.get_dynamic_default_context` merges `get_onboarding_context` |
| Hide / show view | `views/onboarding.py` `OnboardingVisibilityView` (`POST onboarding/hide/` and `onboarding/show/`, names `onboarding_hide` and `onboarding_show`): `LoginRequiredMixin`, HTMX only, superuser only; 400 when there is no company |
| Banner and show link | `templates/home/onboarding.html`, one template with two parts chosen by `part`: `banner` (`#onboarding`) and `link` (`#onboarding-link`, next to the intro line). `home.html` includes it once for each; the views render `part="both"`, so one HTMX response swaps the banner and the link (`hx-swap-oob`) |
| Skip view | `views/onboarding.py` `OnboardingSkipView` (`POST onboarding/skip/<key>/`, name `onboarding_skip`): remembers the skipped step in the session for the active company; the next unfinished step is shown |

### Tests

`dashboard/tests.py` (per-company hide and show, skip, superuser-only views, builder rules), `core/test_onboarding.py`, `leads/tests/test_onboarding.py`, `opportunities/test_onboarding.py`.

---

## Typical flows

1. User creates **folder** → adds **dashboards** → sets one as **default** → home loads that layout.
2. User adds a **chart** or the report's **Detail Table** as a component. Table pages, sorting and exports start from `get_viewable_queryset`, then `apply_report_table_queryset` applies that report's saved filters and column virtual fields. Chart components apply the same report filters. A model registered with `dashboard_component` (including Activity) can be chosen as a component.
3. Third-party client hits **`/dashboard/`** API → JSON mirrors web serializer shape.
4. A superuser opens the home page of a new company → the Get started banner shows the next pending step → **Set Up Now** opens that page → once its data exists the step turns done and the next one becomes current.

---

## Field pickers and extension hooks

The component form and the HTMX field-picker views list a model's columns. `ModuleFieldChoicesView` uses `get_condition_model_fields`, so the list includes editable fields and the audit fields (created and updated, at and by) and leaves out `id`, `pk`, and `additional_info`. Fields that aren't model columns are added through one hook:

| Where | Hook |
|-------|------|
| `ExtraFieldChoicesView` (base of `ModuleFieldChoicesView`, `ColumnFieldChoicesView`, `GroupingFieldChoicesView`, `SecondaryGroupingFieldChoicesView`, `MetricFieldChoicesView`, `YAxisMetricFieldChoicesView`) | `get_extra_choices(model, purpose)` |
| `DashboardCreateForm` (pickers built in `__init__`) | `get_extra_choices(model, purpose)` |

`purpose` is `"condition"` (condition field list), `"detail"` (table column), `"grouping"` (chart grouping / secondary grouping) or `"numeric"` (KPI / Y-axis metric). Both default to `[]`; an `_inherit_view` / `_inherit_form` extension overrides them (a `ViewExtension` on the base class applies to every picker view through base-class resolution).

Rendering reads the same fields from the reports engine's virtual fields (see [reports.md](../reports/reports.md#virtual-fields-and-extensions)): `annotate_component_virtual_fields(queryset, model, component)` in `dashboard/utils.py` annotates the grouping, secondary grouping, metric and column fields before the KPI, chart, chart preview and table code group, aggregate or list them; chart code resolves the grouping field with `resolve_report_field`, and table columns accept virtual fields with `show_in_detail`. Component conditions go through `apply_conditions`, which honours condition-field extensions.

---

## Component conditions, groupings and extension points

The component form and chart/table views were extended in v1.20.0; the details live in their own pages:

| Topic | Page |
|-------|------|
| OR conditions, relative dates and date windows, Between, multi-value Equals, Current User, grouping by date period / number range / related field, Top N, Sort By, funnels, Divide By, list links | [conditions_and_groupings.md](conditions_and_groupings.md) |
| Gauge, Clustered Column, Multi Line and Stacked Target charts, Target Field, `register_target_provider` | [target_charts.md](target_charts.md) |
| `register_table_extras`: extra table columns, row actions, `own_records` | [table_extras.md](table_extras.md) |

---

## Changes in v1.20.0 (week of 2026-12-07)

| Commit | Change |
|--------|--------|
| `389990f8e` | `DefaultDashboardGenerator.list_url` and `filtered_list_url(..., any_of=)` so home cards and chart bars open the records they counted (My Dashboard adds an owner filter across all owner fields, joined by OR). Home page, layout, default-dashboard lookup and report/chart-view dashboards use `get_active_company`. KPIs, charts and tables are built through one `_collect`; a registration that raises is logged with its model and skipped, so one broken component no longer takes the page down. `always_chart` registration flag; charts are no longer cut to the first 8 registrations. `stage_ids` moved into `dashboard/utils.py`. The dashboard default and favourite toggles share `user_can_change_dashboard`. |
| `0507d6268` | `ResetDashboardLayoutOrderView` queues its message and reloads (message shows after reload); a missing dashboard answers with a message, not a 404. |
| `e7fdab2ff` | Each home component carries its own `scopes` (`TEAM_SCOPES`, `SHARED_SCOPES`); `DefaultDashboardGenerator.my_components` is removed. `build_grouped_chart(url_for=, scopes=)`, `build_table_context(scopes=)`. New My Win / Loss donut. |
| `f314ab076` | Optional conditions with per-row AND/OR, relative dates, Between, multi-value Equals, related-field conditions; date and number groupings; `row_limit` (Top N / table limit) and Sort By; stage funnels; the four target charts and `register_target_provider`; `Review jobs`, `bookings` and `ForecastTarget` become `dashboard_component` models. `horilla_crm/funnel.py` moved to `dashboard/funnel.py`. New modules `field_choice_helpers.py` and `target_charts.py`. |
| `e20ed0569` | `target_metric` (Target Field): any module can use the target charts. `Target` no longer needs a period; `metric_aggregate` split from `component_aggregate`. |
| `4c5638903` | Date windows (`WINDOW_DATE_OPERATORS`), `DashboardFieldValueWidgetView` (`dashboard:get_condition_value_widget`), `divide_by` (Divide By) and `ratio_chart_data`; target charts with a Target Field name their series by field. Fix for dashboard tables past the first page and removal of the undefined `bindEventHandlers()` call in `dashboard_detail_view.js` (stated in the commit message; the JS is not documented further here). |
| `870d19e34` | Current User condition value (`CURRENT_USER = "__me__"`), number columns in table components, `table_extras.py` (`register_table_extras`), approvals and review jobs register columns, row actions and own records. The operator select refetches its value box from the dashboard widget view for every field. |
| `3cda0afaf` | Tests moved into the `horilla/contrib/dashboard/tests/` package (see below). |

Migrations are gitignored in this repository: after pulling, run `python manage.py makemigrations dashboard` to pick up `row_limit`, `divide_by`, `target_metric`, `ComponentCriteria.logical_operator`, the new chart types and operators.

---

## Changes in v1.21.0 (week of 2026-12-14)

| Commit | Change |
|--------|--------|
| `ace19ad45`, `7946169e9` | `format_chart_date(value, fmt)` and `format_chart_quarter(value)` in `dashboard/utils.py` format chart labels through `format_date_pattern` (`horilla/contrib/utils/methods.py`), so a Jalali user sees Jalali dates and quarters. |
| `0e7bb5bac` | Date-bucket charts and the cumulative target charts group by the weeks, months, quarters and years of the user's calendar: `bucket_bounds(day, period)`, `_bucket_label`, and a `Case`/When path (`_calendar_bucket_totals`) used instead of `Trunc` when the calendar is not Gregorian. `DateTimeFormatter.period_bounds` now also returns quarters and years. See [conditions_and_groupings.md](conditions_and_groupings.md#date-buckets-date_bucket_series-date_bucket_chart_data). |
| `3a8923b09` | `static/assets/js/horilla_charts.js`: `commonStyles.fontFamily` is a getter. On a page with `dir="rtl"` it returns the font stack of the page body (Vazirmatn, then Inter, as `rtl.css` sets it), so the legend labels are measured and drawn with the same font and the items no longer overlap; left-to-right pages still use `'Inter', sans-serif`. |
| `0dec42e74`, `90eb5edfa` | The chart texts in `horilla_charts.js` go through `gettext` ("Click to view details", "Total", "No Data"). If Django's JS catalog (`/jsi18n/`) did not load, `horilla_charts.js` defines `window.gettext` as a function that returns the English text, so a chart no longer throws and stops rendering. `dashboard_default_home.js` exports `initializeDefaultChart`, `initializeCharts`, `toggleDefaultHomeEditMode`, `saveDefaultHomeOrder` and `resetDefaultHomeToDefault` to `window` before the first `initializeCharts()` call, so the inline `onclick` handlers of `home/home.html` (Reorder) stay defined even when a chart throws. |

---

## Tests

`horilla/contrib/dashboard/tests/` is a package (`__init__.py` says "Dashboard test package."):

| File | Covers |
|------|--------|
| `tests.py` | Onboarding per company and builder rules, component description and required fields (a condition is **not** required), default-toggle hint, `HomeDashboardScopeTests` (scopes rule on all three dashboards, My links list the counted records, My Win / Loss, layout order, personal job cards) |
| `test_conditions.py` | `ApplyConditionsLogicTests` (AND/OR joining, first row ignored, skipped rows), `SpecialConditionTests`, `ComponentFilterUrlTests`, `WindowDateOperatorTests` (the windows, Last 6 Months = this month plus five before, open-ended windows) |
| `test_component_form.py` | `ComponentFormOrConditionsTests`, `StageFunnelTests`, `DateBucketTests`, `TargetChartTests` (Target Field on all four chart types, the missing-target message), plus the Current User, number-column, table-extras and Divide By tests |
| `test_chart_labels.py` | Not Equals with several values, date windows and the lists they open, periods of the formatter's calendar, names instead of ids, one series per value, labels in the user's language |
| `test_tour.py` | The dashboards guided tour |

Run with `python manage.py test horilla.contrib.dashboard`.

---

## Related documentation

- Default dashboard generator (fallback when no default dashboard): [default_dashboard_generator.md](default_dashboard_generator.md)
- Conditions and groupings: [conditions_and_groupings.md](conditions_and_groupings.md)
- Target charts: [target_charts.md](target_charts.md)
- Table extras: [table_extras.md](table_extras.md)
- Onboarding steps registry (how apps add steps): [../../registry/onboarding.md](../../registry/onboarding.md)
- Reports model: [../reports/reports.md](../reports/reports.md)
- Generics chart view: [../generics/views/chart.md](../generics/views/chart.md)
- Sidebar and breadcrumb tags: [../generics/templatetags/horilla_tags/components.md](../generics/templatetags/horilla_tags/components.md)
