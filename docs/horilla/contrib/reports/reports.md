# Horilla Reports app — deep dive (`horilla.contrib.reports`)

## What this app does

- **ReportFolder** — hierarchical organization, per-user favourites, owner-based access (`OWNER_FIELDS = ["folder_owner"]`).
- **Report** — saved definition: underlying model, columns, filters, chart configuration (stored as JSON / FKs—see `models.py` for schema evolution).
- Integrates with **dashboard** app. A report chart or its Detail Table can be added as a dashboard component, and that component uses the report's saved filters.
- **REST API** at `reports/`.
- **Historical trend reports** (new in v1.20.0) — an app declares a proxy class of the abstract `HistoricalTrendModel` for a model whose values are snapshotted over time; each becomes a `<Model> (Historical)` report type. See [Historical trend reports](#historical-trend-reports).
- See [Changes in v1.20.0](#changes-in-v1200-week-of-2026-12-07) for a summary of the week's changes.

---

## App startup (`apps.py`)

`ReportsConfig`:

| Setting | Value |
|---------|--------|
| `url_prefix` | `reports/` |
| `url_namespace` | `reports` |
| `auto_import_modules` | `registration`, `signals`, `menu` |
| `celery_schedule_module` | `celery_schedules` (daily historical snapshot job, see below) |
| API | `reports/` → `horilla.contrib.reports.api.urls` |

---

## Menu (`menu.py`)

Registers main navigation / floating entries for **Reports list**, **builder**, and shortcuts. Default keyboard shortcuts may register on `User` post_save (see keys app) using `reports:reports_list_view`.

---

## Feature registration (`registration.py`)

- **`register_feature("report_choices", "report_models")`** — models that should appear as reportable modules register here.
- **`ReportFolder`** and **`Report`** — `register_model_for_feature` with `import_data`, `export_data`, `global_search`.

---

## Models — usage notes

### `ReportFolder`

- Self-FK **`parent_folder`** for nesting.
- **`favourited_by`** M2M to the user model (`related_name="favourite_report_folders"`). Personal: it replaces the old shared `is_favourite` boolean (migration `0004_remove_report_is_favourite_and_more`). Old stars were not copied to `favourited_by`, so every user starts with an empty Favourites list.
- **`get_detail_view_url`** → `dashboard:dashboard_folder_detail_list` pattern for cross-app navigation (folders appear in dashboard navigator).

### `Report`

- **`report_owner`** FK — **`OWNER_FIELDS = ["report_owner"]`** for own vs all lists.
- **`module`** → `HorillaContentType`, limited by **`report_models`** feature registry.
- **`folder`** optional FK to `ReportFolder`.
- **Serialized query UI** — `selected_columns`, `row_groups`, `column_groups`, `aggregate_columns`, `filters` (see `*_list` properties on the model).
- **Chart** — `chart_type` (ECharts-oriented: column, line, funnel, sankey, …), `chart_field`, `chart_field_stacked`, `chart_value_field`. `chart_value_field` holds one measure (`sum__amount`, or a plain field name meaning sum) or several joined by commas (`sum__budget,sum__cost`); see [Charts](#charts-multiple-measures-funnel-top-n).
- **`chart_limit`** — `PositiveSmallIntegerField(null=True, blank=True)`, verbose name "Show Largest Groups" (Top N). Empty shows every group.
- **Sharing** — `shared_with` M2M.
- **`favourited_by`** M2M to the user model (`related_name="favourite_reports"`). Personal favourites, see [Favourites](#favourites-per-user).
- **`model_class`** property resolves the ORM class from `module`.

---

## Forms (`forms.py`)

### `ReportForm` (`HorillaModelForm`)

- **`field_order`**: `name`, `module`, `folder`, `selected_columns`, `report_owner`
- **`Meta.fields = "__all__"`**
- **`Meta.exclude`**: `row_groups`, `column_groups`, `aggregate_columns`, `filters`, `chart_type`, `chart_field`, `chart_field_stacked`, `chart_value_field`, `chart_limit`, `favourited_by`, `shared_with` (builder/chart UI uses other views)
- **`__init__`**: folder queryset, module HTMX → column picker, `SelectMultiple` for `selected_columns` (unchanged)
- **View**: `report_owner` in **`hidden_fields`**

### `ChangeChartReportForm` (`HorillaModelForm`)

- **`field_order`**: `chart_type` only
- **`Meta.exclude`**: all other `Report` columns (including `chart_limit` and `favourited_by`)
- **`__init__`**: filters `chart_type` choices when grouping count ≤ 1 (unchanged)

Pivot/chart configuration views may still declare their own `fields` on **`HorillaSingleFormView`**; those are separate from these two form classes.

---

## CRUD and configuration views (`views/report_crud.py`)

Nine views cover report lifecycle and chart configuration.

### Report management

| View | Base | Purpose |
|------|------|---------|
| `CreateReportView` | `HorillaSingleFormView` | Create report with module + column selection |
| `UpdateReportView` | `HorillaSingleFormView` | Edit report metadata (name, folder, description) |
| `MoveReportView` | `HorillaSingleFormView` | Move report to a different folder |
| `MoveFolderView` | `HorillaSingleFormView` | Move a folder to a new parent folder |
| `ReportUpdateView` | `DetailView` | Configuration panel interface (opens chart/column editor) |
| `GetModuleColumnsHTMXView` | `View` | HTMX endpoint; returns dynamic column widget when module changes |
| `DiscardReportChangesView` | `View` | Clears session preview data (`report_preview_{pk}`) |
| `SaveReportChangesView` | `View` | Persists session preview data to the `Report` model |

### Chart configuration

| View | Base | Purpose |
|------|------|---------|
| `ChangeChartTypeView` | `HorillaSingleFormView` | Unified chart-type + chart-field selector; filters choices based on group count; also takes a second measure (`chart_value_field_2`) |

**Chart type filtering** — `ChangeChartTypeView.__init__` removes stacked chart types when `row_groups` count ≤ 1, keeping the choice list relevant. The "Stack by" field (`chart_field_stacked`) is hidden for non-stacked chart types via `form_invalid()` which rebuilds field choices dynamically on each render.

**Second measure** — `ChangeChartTypeView` adds a non-model form field `chart_value_field_2` ("Second Y-axis (compare with)", optional, numeric choices). On save, if both measures are set and differ, they are joined as `"<first>,<second>"` into `chart_value_field` (a second value equal to the first is ignored). When the form is built, `chart_value_field` is split on the first comma back into the two selects (`chart_value_field_2` is also kept across HTMX re-renders of the GET form).

**Preview mode** — editing stores incremental changes in `request.session["report_preview_{pk}"]`. `SaveReportChangesView` moves session data to the database; `DiscardReportChangesView` removes it. `chart_limit` is part of `TEMP_REPORT_FIELDS` (`views/toolkit/report_helper.py`), so a Top N change made in the panel follows the same preview/save/discard cycle as the other chart settings. This allows multi-step configuration without committing after every interaction. Save and Discard then reload the report's detail URL.

**Rows and exports** — the detail table, preview and export start from `get_viewable_queryset` (see [list owner filtration](../generics/views/list.md#step-g-ownership-permission-filtration)), so a user with only `view_own` on the report's model sees the same records as on that model's list. Export also requires `reports.export_report` or `reports.export_own_report`, and the matching export permission on the model when the model defines one.

**Related fields** — a relation expands only to fields registered in `horilla.contrib.generics.related_fields` (the user's department, role and company). `register_report_related_fields(app_label, model_name, relations)` overrides that list for one report model, or passes an empty list so the relation itself stays selectable and its fields do not. The Detail Table uses the generic list scroll and has its own **Add to Dashboard** action (`component_type=table_data`).

**Owner access control** — create/update views check `reports.add_report` / `reports.change_report` permissions or confirm `report_owner == request.user` before allowing edits.

**Own-record permissions in the lists** — each action follows one rule: the global permission acts on any record, the own permission (`change_own_report`, `delete_own_report`) acts on records the user owns (`report_owner` for reports, `report_folder_owner` for folders). Folders have no permissions of their own (`ReportFolder` is `@permission_exempt_model`): they follow the Report permissions.

- `REPORT_ACTION_PERMS` and `REPORT_FOLDER_ACTION_PERMS` (`views/core.py`, the change and delete permissions, global and own) decide whether the report, favourite report, folder, favourite folder and folder detail lists show the Actions column (`has_any_perms`); each button is still checked per row in `reports/object_actions.html` (the model's `actions()` / `actions_detail()` give it `kind`, `owner` and `move`).
- `ReportFolderDetailView` lists only the sub-folders and reports the user may view by record (`get_viewable_queryset`, then `limit_reports_to_viewable_modules` for reports) and shows the Actions column only when some row has an action (`_has_row_action`).
- `MarkReportAsFavouriteView` and `MarkFolderAsFavouriteView` are described under [Favourites](#favourites-per-user): they are no longer gated by the change permission.
- On the report detail page, `can_edit_report` (`check_record_change_access`) controls Change Chart. `can_add_to_dashboard` controls Add to Dashboard and the details-table dropdown; it comes from `user_can_add_report_to_dashboard(user)` in `views/toolkit/report_helper.py`, true for a superuser or a user with `dashboard.change_dashboard` or `dashboard.change_own_dashboard`, because adding a report changes the dashboard, not the report.
- The discard button of an edited report shows a rotate-left icon and is labelled Discard Changes.

## Default reports and query behavior

### Discovery (`LoadDefaultReportsModalView`)

`LoadDefaultReportsModalView` (`views/default_reports.py`) walks every installed app's `report_files` (for example `report_data/reports.json`) and reads the `reports.report` and `reports.reportfolder` fixture entries. Changes in v1.20.0:

- Reports whose `name` already exists in `Report` are not offered again (`existing_names`).
- Each offered report gets a `group`: the name of its fixture folder (looked up by the folder pk in the same file), falling back to the app's verbose name or label. Context now carries `report_groups` (`[{"name", "reports"}]`, in discovery order) next to the flat `reports` list. Each report dict has `name`, `folder`, `group`, `chart_type` (underscores replaced by spaces), `module`, `app_label` and `source_file`.
- `reports/load_default_reports.html` renders the groups: a folder list with counts on the left; the folder header and report cards (with chart type) on the right; a search box, Select All and a selected counter.

### Creation (`CreateSelectedDefaultReportsView`)

- Creates the selected definitions and resolves their `HorillaContentType` modules in one bulk lookup for the distinct `(app_label, model)` pairs.
- When a pair is missing, `_ensure_content_type(app_label, model_name)` creates it on demand (`ContentType.objects.get_for_model(model, for_concrete_model=False)`) and re-queries `HorillaContentType`. This matters for "(Historical)" proxy models, whose content types may not exist before `migrate` or the first snapshot. A model that is not installed (`LookupError`) still skips that report.
- `chart_value_field` and `chart_limit` are now read from the fixture, in addition to `chart_type`, `chart_field` and `chart_field_stacked`.

Default report folders are cached by name for the duration of the request, so repeated reports in the same folder reuse one `get_or_create()` result. This also preserves recursive parent-folder creation.

### Shipped default reports

The curated set lives in each app's `report_data/reports.json` (`horilla/contrib/activity` and `horilla_crm/{accounts,campaigns,contacts,forecast,leads,opportunities}`; contacts, forecast and activity gained `report_files` in `apps.py`). In the working tree these files define 27 reports; the commit message describes the overall cut as 50 down to 33 (the extra reports are presumably in `horilla_crm/load_data/report.json`, the demo data file, which was not counted here).

| App | Reports (chart type) |
|-----|----------------------|
| Opportunities | Opportunity Pipeline (funnel, `sum__amount`), My Open Opportunities, Open Pipeline by Owner, Closing Next 30 Days, Closed Won Revenue by Month, Win/Loss Analysis, Opportunities by Lead Source, and the trend reports Pipeline Trend and Pipeline by Stage Over Time (line, on `opportunityhistory`) |
| Leads | Leads by Source, Leads by Status (funnel), My Open Leads, Converted Leads by Source |
| Accounts | Accounts by Industry, Top 10 Accounts by Revenue (`chart_limit` 10) |
| Campaigns | Campaign ROI, Campaign Lead Conversion (two measures, `chart_limit` 10), Campaigns by Status |
| Contacts | Contacts by Source |
| Forecast | Forecast vs Target by Owner (three measures, `chart_limit` 10), Forecast vs Target Trend (line, on `forecasthistory`) |
| Activity | Activities by Type, My Open Tasks, Tasks Due in the Next 7 Days |

Trend reports store their module as `{"app_label": "reports", "model": "<model>history"}`, which is why content types are created on demand.

`ReportsListView` and `FavouriteReportsListView` use
`select_related("module")` because the `module_verbose_name` list column reads
the report's `HorillaContentType`. New report list querysets should retain this
eager loading to avoid one content-type query per visible row.

---

## Favourites (per user)

Favourites were one shared boolean (`is_favourite`) and are now per user (commit `518862e3b`).

| Item | Behavior |
|------|----------|
| Storage | `Report.favourited_by` (`related_name="favourite_reports"`) and `ReportFolder.favourited_by` (`related_name="favourite_report_folders"`) |
| Toggle | `MarkReportAsFavouriteView` / `MarkFolderAsFavouriteView` (`views/core.py`): POST only, `htmx_required`, add the current user to `favourited_by` or remove them. `GET` renders `403.html` |
| Permission | `reports.view_report` / `reports.view_own_report` (folders follow the same Report permissions). Any user who can view the row can star it; the change permission is no longer needed. The report toggle also goes through `get_accessible_report_or_404` |
| Response | Empty `HttpResponse("")`; the star is switched in the browser. On an access error a message is added and the page reloads (`ScriptResponse(reload=True)`) |
| Lists | `FavouriteReportsListView` filters `favourited_by=request.user`; the favourite folders list uses `parent=None, favourited_by=request.user` |
| Templates | The star in `reports/object_actions.html` shows for every user and is highlighted only when the current user starred the row |
| API | The `is_favourite` filter field was removed from `api/views.py`; `?is_favourite=true` is now ignored. The API docs example uses `?company=1` |
| Migration | `0004_remove_report_is_favourite_and_more`. Old shared stars are not migrated to anyone |

---

## Filters (operators)

Report filters use the list-filter operator set (`generics.filters.OPERATOR_CHOICES`) plus report-only additions in `utils.py`.

| Name | Purpose |
|------|---------|
| `REPORT_DATE_OPERATORS` | `(key, label)` pairs: `last_7_days`, `last_30_days`, `last_90_days`, `next_7_days`, `next_30_days`, `next_90_days`, `last_week`, `next_week`, `last_month`, `next_month`, `this_quarter`, `last_quarter`, `next_quarter`, `last_year`, `next_year` |
| `CURRENT_USER_OPERATOR` | `"is_me"` (label "Is Me") |
| `NO_VALUE_OPERATORS` | now also contains every date operator key and `is_me`, so no value input is shown for them |
| `get_report_date_bounds(operator)` | Inclusive `(start, end)` dates relative to `timezone.localdate()`, or `(None, None)` for an unknown operator. Day ranges exclude today (`last_*_days` is `today-N .. today-1`, `next_*_days` is `today+1 .. today+N`); weeks start on Monday; quarters are calendar quarters |
| `get_report_filter_operators(model_class, field_name)` | For `date`/`datetime` fields the date operators are inserted before "Is Empty" (`isnull`); for a foreign key to the user model (`_is_user_field`) "Is Me" is inserted at position 1 |
| `build_report_filter_q(model_class, field, operator, value)` | `is_me` returns `Q(field=request.user)` using `get_current_request()`; with no authenticated user it returns `Q(pk__in=[])` (match nothing, never everything). Date operators use `get_report_date_bounds` first, then fall back to `get_relative_date_bounds` (the list filter's operators such as fiscal periods); a start equal to the end becomes an exact match |

`ReportExportView.OPERATOR_PHRASES` (the "Filtered By" recap of the Excel/PDF export) has a phrase for each new operator (for example `last_7_days` is "is in the last 7 days", `last_week` is "was last week", `is_me` is "is me").

The filter panel JS (`static/reports/js/report_filter_panel.js`) was adjusted for the new operators.

---

## Charts: multiple measures, funnel, Top N

All chart building is in `views/report_detail.py` (`ReportDetailView.generate_chart_data`).

### Multiple measures

`parse_chart_value_specs(raw)` splits `chart_value_field` on commas into `[(metric, field), ...]`. A part with `__` is `metric__field` (`sum`, `avg`, `min`, `max`; an empty metric means `sum`), a plain name means `sum`. Every value field is added to the DataFrame columns. The first measure drives single-series charts, the funnel and stacked charts.

When the chart has a chart field, `len(value_specs) > 1` and `chart_type` is in `MULTI_MEASURE_CHART_TYPES = ("bar", "column", "line")`, `_multi_measure_chart_data` returns one series per measure over the same categories: `type = "clustered_column"` for bar and column, `"multi_line"` for line. Series are named after the field's verbose name, with ` (metric)` appended when the metric is not `sum`. Category labels are limited by Top N (using the first measure), duplicate display names get a ` (n)` suffix, and each category keeps a drill-down URL (`apply_filter`, `field`, `operator=exact`, `value`) when the field is drillable.

### Funnel charts

For `chart_type == "funnel"`, `_stage_funnel_rows` asks `get_report_funnel(model_class, chart_field)` for a builder and calls `builder(queryset, chart_field, value_field)`, expecting rows `{"name", "count", "total", "ids"}` in funnel order; rows with `count == 0` are dropped. It is skipped (plain grouping used) when there is no queryset, no builder, or a value field whose metric is not `sum`. Errors are logged and fall back to the plain grouping. Chart values are `total` when a value field is set, else `count`; drill-down uses the first id's value.

Registration API (`utils.py`):

| API | Role |
|-----|------|
| `register_report_funnel(app_label, model_name, field_name, builder)` | Funnel builder for one model field. Call from the model app's `registration.py` |
| `register_default_report_funnel(builder)` | Builder used for every stage field (a relation to a model with both `stage_type` and `order`; `_is_stage_field`) that has no specific registration |
| `get_report_funnel(model_class, field_name)` | Specific builder, else the default for stage fields, else `None` |

The dashboard app registers `stage_reach_counts` (`horilla/contrib/dashboard/funnel.py`) as the default (`dashboard/registration.py`), so a funnel on `Opportunity.stage` or `Lead.lead_status` counts the records that reached each stage (from the audit log), the same as the dashboard funnels. Lost stages are left out. Reports does not import any CRM app. (The original commit registered the builder per CRM model; the current tree uses the generic default.)

### Show Largest Groups (Top N)

`Report.chart_limit` keeps only the N largest groups of the first available field among row groups, column groups and `chart_field` (`_apply_top_limit`). Groups are ranked by the first aggregate column whose function is not `count`, else the chart's first measure, else the record count. The DataFrame (chart and pivot), the details queryset (`field__in=keys`) and the record count are cut to the same groups, and the context gets `top_limit_note` `{"limit", "shown", "total", "field"}` when groups were left out. Not applied for `line`, `funnel` or `area` charts (time series and funnels keep every group), when the DataFrame is empty, or when there are no more groups than the limit. `_limit_top_groups` applies the same cut to a grouped series, sorted largest first.

`UpdateTopLimitView` (`views/report_preview.py`, URL `update-top-limit/<int:pk>/`, name `reports:update_top_limit`): POST only, needs `reports.view_report` or `reports.view_own_report`. It reads `chart_limit`, accepts an integer from 1 to 500 (anything else, including empty, means all groups), stores it in `request.session["report_preview_{pk}"]["chart_limit"]` and re-renders the report with the preview. The panel shows a "Show Largest Groups" select ("All groups", Top 1, 3, 5, 10, 15, 20, 25, 50) only when the report has row or column groups.

### Other detail-view changes

- Detail table columns skip a column that is not a field of the model (for example a related path such as `opportunity__name`) instead of raising `FieldDoesNotExist`.
- `ReportDetailDataMixin` lets a report model label its own values: if the model class has `format_report_value(field_name, value)` and it returns a non-`None` label, that label is the display and composite key (used for snapshot dates).
- A `line` chart on a model with `is_historical_trend = True` and more than one group builds a stacked series (one line per group, `type = "multi_line"`).

---

## Report types registered by CRM apps

A model becomes a report type with `register_model_for_feature(..., features=["report_choices"])`. Related-field lists come from `register_report_related_fields`.

| Report type | Registered in | Related fields |
|-------------|---------------|----------------|
| `forecast.Forecast` | `horilla_crm/forecast/registration.py` | (none) |
| `opportunities.OpportunityContactRole` | `horilla_crm/opportunities/registration.py` | `opportunity`: `name`, `amount`, `close_date`, `expected_revenue`, `probability`; `contact`: `first_name`, `last_name`, `email` |
| `campaigns.CampaignMember` | `horilla_crm/campaigns/registration.py` | `campaign`: `campaign_name`, `status`, `campaign_type`, `start_date`; `lead`: `first_name`, `last_name`, `lead_company`, `lead_source`, `is_convert`; `contact`: `first_name`, `last_name`, `email`, `contact_source` |
| `contacts.ContactAccountRelationship` | `horilla_crm/contacts/registration.py` | `contact`: `first_name`, `last_name`, `email`; `account`: `name`, `industry`, `annual_revenue`, `account_type` |
| Stage types for filters | leads, opportunities | `Lead.lead_status` -> `stage_type`; `Opportunity.stage` -> `stage_type` (Win/Loss and Lost Leads reports) |

These are the "joined" report types: one row per relation, with the related record's fields selectable as columns. Activities (`horilla/contrib/activity`) also ship default reports. Demo data for these types is configured in each app's `apps.py` `demo_data` (contact roles and splits: `horilla_crm.opportunities.demo.prepare_contact_roles` / `prepare_splits`; campaign members: `load_data/campaign_member.json`).

---

## Historical trend reports

Implemented in `horilla/contrib/reports/models.py` (`HistoricalSnapshot` and the abstract `HistoricalTrendModel`); the reports app knows no other app. `historical.py` and `register_historical_trend` no longer exist.

### Declaring a history model

An app remembers the values of one of its models by declaring a proxy of `HistoricalSnapshot` that also extends `HistoricalTrendModel`, in its own `models.py`:

```python
class OpportunityHistory(HistoricalTrendModel, HistoricalSnapshot):
    tracked_model = "opportunities.Opportunity"
    tracked_fields = ["amount", "stage", "stage__stage_type"]

    class Meta:
        proxy = True
        verbose_name = _("Opportunity (Historical)")
```

The proxy lives, and migrates, in the app that owns the tracked model (`opportunities/0004_opportunityhistory.py`, `forecast/0002_forecasthistory.py`). No register call is needed: `HistoricalTrendModel.__init_subclass__` adds every subclass that sets `tracked_model` to `HistoricalTrendModel.history_models`, the way an onboarding step registers itself. If the tracked model is not installed, `get_tracked_model()` returns `None`, a warning is logged and the proxy is skipped. Currently declared:

| Proxy | Tracked model | Tracked fields |
|-------|---------------|----------------|
| `opportunities.OpportunityHistory` | `opportunities.Opportunity` | `amount`, `expected_revenue`, `probability`, `stage`, `stage__stage_type`, `close_date`, `owner`, `forecast_category`, `account` |
| `forecast.ForecastHistory` | `forecast.Forecast` | `target_amount`, `pipeline_amount`, `best_case_amount`, `commit_amount`, `closed_amount`, `owner`, `status`, `period` |

The manager of the proxy (`HistoricalTrendManager`) returns only the rows of the tracked model's content type, and `history_key(name)` turns `stage__stage_type` into `stage_stage_type`, because a report field name cannot contain a double underscore.

### Storage: `HistoricalSnapshot`

| Field | Type |
|-------|------|
| `content_type` | FK to `HorillaContentType` (`related_name="+"`) |
| `object_id` | `PositiveBigIntegerField` |
| `snapshot_date` | `DateField`, the first day of the period |
| `values` | `JSONField(default=dict)` |
| `company` | FK to `core.Company`, nullable |

Constraint `unique_snapshot_per_record_per_day` on (`content_type`, `object_id`, `snapshot_date`); index `hist_snap_model_date` on (`content_type`, `snapshot_date`). The class attribute `is_historical_trend = True` and the classmethod `format_report_value` label `snapshot_date` as the period ("Nov 2026" for month, "Week of 01 Nov 2026" for week, "01 Nov 2026" for day). The labels are made with `format_date_pattern` (`horilla/contrib/utils/methods.py`), so a Jalali user sees Shamsi dates, and "Week of" is the translatable string `_("Week of %(date)s")`. Created in migration `0004`; the proxy models are created by the migrations of the apps that declare them.

`HistoricalTrendModel.snapshot_values(instance)` returns `{"record_name": str(instance), <field>: value, ...}` for the class's `tracked_fields`. Decimals are stored as strings, dates and datetimes as ISO strings, `None` values are omitted (the key is missing and reads as empty). A foreign key stores its id and its display name under `<field>_label`, so an old stage or owner keeps the name it had. A related value (`stage__stage_type`) is stored under `stage_stage_type`.

### Snapshot job

| Classmethod | Behavior |
|-------------|----------|
| `HistoricalSnapshot.granularity()` | `settings.HISTORICAL_TREND_GRANULARITY`: `"day"`, `"week"` or `"month"` (default and fallback `"month"`) |
| `HistoricalSnapshot.period_start(day=None)` | First day of the period: the day itself, the Monday of the week, or the first of the month, depending on `granularity()` |
| `HistoricalTrendModel.take_snapshots(snapshot_date=None)` | Runs `take_snapshot(period)` for every declared proxy (and makes sure its content type exists). Returns `{"app.Model": rows written}` |
| `<Proxy>.take_snapshot(period)` | Reads every record of the tracked model (the `all_objects` manager when present, so all companies), builds the rows and, in one transaction, deletes that model's rows for the period and bulk-creates the new ones (batch size `BATCH_SIZE = 1000`). One row per record per period: later runs in the same period replace the rows, so the last run holds the closing values |
| `HistoricalSnapshot.prune(retention_months=None, today=None)` | Rows older than the retention (`settings.HISTORICAL_TREND_RETENTION_MONTHS`, default `DEFAULT_RETENTION_MONTHS = 24`) are thinned to the last row per record per month. Month granularity already has one row a month, so mainly day and week rows are removed. Returns the number deleted |

Scheduling: `celery_schedules.py` defines `HORILLA_BEAT_SCHEDULE["take-historical-snapshots-daily"]` running `horilla.contrib.reports.tasks.take_historical_snapshots` at 01:00 every day (`crontab(hour=1, minute=0)`); the task runs `HistoricalTrendModel.take_snapshots()` then `HistoricalSnapshot.prune()`. Manual run: `python manage.py take_historical_snapshots` (prints rows written per model and the number of rows thinned).

### The "(Historical)" report model

Each proxy is a proxy of `HistoricalSnapshot` (`app_label` of its own app, verbose name "<Model> (Historical)"). `HistoricalTrendModel.register_reports()` runs once from `reports/registration.py`, after all models are loaded, and calls `register_report()` on every proxy. That registers it with `report_choices`, so it appears in the Module list, and registers virtual fields (see below): `record_name` ("Record", shown in detail) and each tracked field. A foreign key is exposed as the stored label text; a related value (`stage__stage_type`) is exposed as "Stage - Stage Type" with the field's choices; other fields are cast from the JSON value to the field's own type (`Decimal`, `Float`, `Integer`, `DateTime`, `Date`, `Boolean`, else text). Text values are cast to a plain text column so `exact`/`contains` filters compare text instead of JSON. The `snapshot_date` column is the time axis, and a line chart with a second grouping draws one line per group.

Edge cases: a report on a historical type has no data until the first snapshot runs; demo loading generates twelve months of opportunity history (`horilla_crm.opportunities.demo.generate_opportunity_history`, which uses `OpportunityHistory.snapshot_values`) so the shipped trend reports have data. The shipped trend reports point to the declaring app's label (`opportunities.opportunityhistory`, `forecast.forecasthistory`), not `reports`.

---

## Removed views (commit `4a668f3c1`)

These were still routed but no template, script or Python code called them. Their URLs now return 404.

| View | URL name removed | Path |
|------|------------------|------|
| `UpdateFilterOperatorView` | `reports:update_filter_operator` | `update-filter-operator/<int:pk>/` |
| `UpdateFilterValueView` | `reports:update_filter_value` | `update-filter-value/<int:pk>/` |
| `UpdateFilterLogicView` | `reports:update_filter_logic` | `update-filter-logic/<int:pk>/` |
| `CloseReportPanelView` | `reports:close_report_panel` | `close-panel/<int:pk>/` |
| `ChangeChartFieldView` | `reports:change_chart_field` | `change-chart-field/<int:pk>/` |

The filter panel applies its rows through the apply-filters view (operator, value and AND/OR sent as fields of one form), and charts are changed through `ChangeChartTypeView`. `UpdateFilterValueView` also could fail with a server error for an unknown field (it saved the field in the session preview filters). The imports of these views, the `ReportDetailView` import in `report_preview.py` and the `redirect` import in `report_crud.py` were removed with them.

---

## Filter row pages: permission and HTMX

`ReportFilterRowView` and `ReportFilterRowBodyView` ("Add more filter" row pages, `views/report_preview.py`) are now decorated with `permission_required_or_denied(["reports.view_report", "reports.view_own_report"])` and `htmx_required`. A direct browser visit answers with the 405 page. If `get_accessible_report_or_404` raises `PermissionDenied`, they render `403.html` with `{"embed": True}` inside the filter panel rather than a raw 403. `UpdateTopLimitView` uses the same permission decorator.

---

## Changes in v1.20.0 (week of 2026-12-07)

| Commit | Summary |
|--------|---------|
| `518862e3b` (Dec 9) | Favourites per user (`favourited_by` M2M replaces `is_favourite`); any viewer can star; filter row pages require the view permission and HTMX |
| `4a668f3c1` (Dec 9) | Removed five uncalled views and their routes |
| `01585e4c0` (Dec 10) | Funnel charts through a registered builder; Is Me and date operators; second chart measure; Top N (`chart_limit`, `UpdateTopLimitView`); new report types (forecast, contact roles, campaign members, contact account relationships); historical trend reports (`HistoricalSnapshot`, `HistoricalTrendModel`, daily task, management command; first built in a `historical.py` module, since moved into `models.py`); curated default reports and a grouped "Select Default Reports" dialog; demo data for the new types |

Schema: one migration, `0004_remove_report_is_favourite_and_more` (drops `is_favourite`, adds `chart_limit` and `favourited_by`, creates `HistoricalSnapshot`). The proxy history models are created by the migrations of the apps that declare them (`opportunities/0004`, `forecast/0002`), not by the reports app.

---

## Changes in v1.21.0 (week of 2026-12-14)

| Commit | Summary |
|--------|---------|
| `7946169e9` | `HistoricalSnapshot.format_report_value` labels month, week and day through `format_date_pattern` (user's calendar); `"Week of %(date)s"` is translatable and needs its entry in the locale files. The From and To dates of an export schedule (`mail/models.py`) use `format_date_pattern` too. |
| `9598264a3` | The labels of the fields of the Opportunity and Forecast history reports (for example "Stage - Stage Type") are built lazily through `_title_lazy`, so they follow the active language instead of being fixed when the app starts. `reports_tags.py` adds the `aggregate_label` filter (translates "Sum of Amount", "Avg of ...", "Count of ...", "Max of ...", "Min of ...", display only) and `pivot_col_label` (translates the "Count" column heading); `partials/pivot_table.html` uses them, and the English names stay the keys of the pivot links and lookups. `ReportDetailView`: when the report's model no longer exists, the report is deleted as before, but a `ProtectedError` (a dashboard component uses the report) now shows an error message and redirects to the report list instead of returning a 500. |
| `e98fe5707` | `GetModuleColumnsHTMXView.get_columns_widget_html` also catches `ValueError` and `TypeError` when looking up the module: a non-numeric or unknown module leaves the columns field empty and shows `The selected module "<value>" is invalid.` in the shared error box (nothing is shown when no module is chosen). |
| `e925b2d35` | `CreateReportView.form_invalid` catches `ValueError` and `TypeError` next to `DoesNotExist` in the content type lookup, so a non-numeric module re-renders the form with its "Select a valid choice" error instead of a 500. |
| `823e278ee` | The report and folder list templates and the row action templates were merged into `report_list_view.html` and `reports/object_actions.html` (already documented above). |

---

## Signals (`signals.py`)

May update denormalized counts when reports run on a schedule, or touch `RecentlyViewed`—read module for senders.

---

## Typical flows

1. User builds a **lead pipeline** chart → saves **Report** row in folder.
2. User pins report to **Dashboard** component → `DashboardComponent` references report PK (see dashboard models).
3. API consumer lists **`/reports/`** → serializer returns metadata without executing heavy query until `run` endpoint.

---

## Virtual fields and extensions

A **virtual field** is a value computed with `queryset.annotate()` that has no database column (Opportunity registers `days_open`, `close_month`, …). Column pickers, filters, row/column groups, previews, the detail table and exports all resolve them through `horilla.contrib.reports.utils`:

| API | Role |
|-----|------|
| `register_virtual_field(app_label, model_name, field_name, verbose_name, annotation, choices=None, show_in_detail=False)` | Static registration from an app's `registration.py` |
| `ReportFieldProvider.get_virtual_fields(model_class)` | Extension seam for fields that come from the current request or user (company-scoped, runtime-created, permission-filtered). Resolved through `get_report_field_provider()`; override with an `_inherit_view` extension. Returns `{name: VirtualField}` |
| `VirtualField(name, verbose_name, annotation, choices=None, show_in_detail=False)` | `choices` makes it groupable; `show_in_detail` makes it a column of the report detail table (the rows carry the annotated value); `is_relation` is `False` |
| `detail_virtual_fields(model)` | Column-picker entries (`name` / `verbose_name` / `field_type`) for virtual fields with `show_in_detail` |
| `virtual_field_choices(model, purpose)` | `(name, label)` pairs for a picker; `purpose` is `"detail"`, `"grouping"` (has choices) or `"numeric"` (number output) |
| `annotate_virtual_fields(queryset, model, names)` | Annotate the virtual fields named in `names` |

`_virtual_fields_for(model)` merges the registry with the provider's fields, so every helper above sees both. The Columns tab of the report panel (panel context, `SearchAvailableFieldsView`, `AddColumnView`) and the detail table (`ReportDetailView`) include virtual fields that have `show_in_detail`; virtual fields without it keep working for grouping, filtering and aggregation only. Known limits: every virtual field is listed as numeric in the Y-axis choices, and the detail table cannot sort by a virtual column.

The Custom Fields app supplies `cf_<id>` virtual fields through `ReportFieldProvider` — see [field_management/README.md](../../../../horilla/contrib/field_management/README.md#reports-and-dashboards).

---

## Templates

- **List sidebar** — `report_list_view.html` (the shell of every report and folder list page; the view gives `sidebar_active` and `folder_page`) includes `partials/report_sidebar.html`. Pass `active` as `all_reports`, `all_folders`, `folders`, or `reports`. The include marks that one link with `{% hx_anchor %}` `variant="submenu"`. These pages do not load `reports_tags`, so the query string is `url|add:"?"|add:request.GET.urlencode`.
- **Folder trails** — `report_list_view.html` renders (for the folder pages, `folder_page`) `{% breadcrumb_nav breadcrumbs %}`.
- **Chart menu** — `report_detail.html` loads `reports_tags`, so `{% hx_anchor variant="base" %}` builds its URLs and click scripts with `concat`. Change Chart opens `#modalBox` at `change_chart_url|concat:"?total="|concat:total_groups_count`. Export as PDF and Export as PNG share `{% with chart_id=report.pk|stringformat:"s" %}` and pass that id into `hx_on_click`, which renders `hx-on:click`. Add to Dashboard is shown only when `total_groups_count > 0`, and its `hx-get` is `report_to_dashboard_url|concat:"?report_id="|concat:report.pk`.

---

## Related documentation

- Dashboard models referencing `Report`: [../dashboard/dashboard.md](../dashboard/dashboard.md)
- Chart views in generics: [../generics/views/chart.md](../generics/views/chart.md)
- Report detail chart menu (`{% hx_anchor %}` `variant="base"`, with `concat` for the query and the export script) and the shared folder sidebar (`partials/report_sidebar.html`): [../generics/templatetags/horilla_tags/components.md](../generics/templatetags/horilla_tags/components.md)
