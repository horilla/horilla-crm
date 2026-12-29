# Dashboard component conditions, groupings and chart options

Everything below applies to custom components (`DashboardComponent`) built with the Add Component form, not to the generated home page. Source: [utils.py](../../../../horilla/contrib/dashboard/utils.py), [field_choice_helpers.py](../../../../horilla/contrib/dashboard/field_choice_helpers.py), [forms.py](../../../../horilla/contrib/dashboard/forms.py), [views/chart.py](../../../../horilla/contrib/dashboard/views/chart.py), [views/dashboard_helper.py](../../../../horilla/contrib/dashboard/views/dashboard_helper.py), [views/condition_widget.py](../../../../horilla/contrib/dashboard/views/condition_widget.py). Overview: [dashboard.md](dashboard.md).

---

## Conditions (`ComponentCriteria`)

### Optional, ordered, AND/OR

- A component may have **no conditions**; it then counts every record the user can see (`test_a_condition_is_not_required`).
- Rows are read in `("sequence", "pk")` order. Each row has `logical_operator` (`and` default, `or`) saying how it joins **the rows before it**, left to right, like the list page's filter rows. The first row's value is ignored. There is no precedence or grouping.
- Rows without a value (and an operator that needs one) are skipped and take no part in the join.

`apply_component_conditions(queryset, conditions)`:

1. `conditions = with_current_user(conditions)` (see below).
2. If no row after the first has `or`, each condition is applied in turn with `_condition_queryset`, which uses `_special_condition_q` first and falls back to `apply_conditions` (value types, related fields, custom fields).
3. With an OR, each condition is evaluated against `model._base_manager.all()`, turned into `Q(pk__in=matching.values("pk"))`, and the Qs are combined left to right with `|` or `&`. Conditions that matched nothing restrictable (`not matching.query.where`) are skipped.

`_special_condition_q(model, condition)` builds a `Q` for what `apply_conditions` does not read, using the list page's own `HorillaFilterSet`, so a component and the list it links to agree. It returns `None` to skip the row and `_NOT_SPECIAL` for ordinary conditions:

| Case | Behaviour |
|------|-----------|
| Operator in `WINDOW_DATE_OPERATORS` | `field >= start` and `field <= end`; a `DateTimeField` is compared by `__date` |
| Operator in `RELATIVE_DATE_OPERATORS` (Today, This Month, fiscal periods...) | `list_filter._relative_date_q(...)` |
| `between` | value is `"start,end"`; `list_filter._build_row_q(...)` |
| `exact` with a comma-separated value on a choice or relation field | `field__in=[...]` (Owner is A or B) |
| `ne` with a comma-separated value on a choice or relation field | `~Q(field__in=[...])` (Status is neither A nor B) |
| Unknown field path (custom fields) | `_NOT_SPECIAL`, left to `apply_conditions` |

Conditions can also use flags, numbers, dates, choices and related fields such as `Stage - Stage Type` (`stage__stage_type`) through `get_extra_condition_field_choices` / `get_related_field_choices` in `field_choice_helpers.py` (users and the bookkeeping relations `company`, `created_by`, `updated_by` are skipped). A saved or just-submitted field always stays selectable, and an added row lists the same fields as the first.

### Date windows

`WINDOW_DATE_OPERATORS` (take no value; also members of `NO_VALUE_CONDITION_OPERATORS`):

| Operator | Label | Range (inclusive, `timezone.localdate()` = today) |
|----------|-------|-------------------------------------------------|
| `next_7_days`, `next_30_days` | Next 7 / 30 Days | today .. today + N days |
| `last_7_days`, `last_30_days` | Last 7 / 30 Days | today - N days .. today |
| `last_6_months` | Last 6 Months | first day of the month five months back .. last day of this month, in the calendar the user reads dates in |
| `in_the_past` | In the Past | `date.min` .. yesterday |
| `until_next_7_days` | Up to Next 7 Days | `date.min` .. today + 7 days |

`_window_bounds(operator, today)` returns the pair. The two open-ended ones have no start, so long-overdue records are included. When a chart groups the same date field by period, `_window_range(conditions, field_name)` feeds `since`/`until` into `date_bucket_series`, so months inside a window (but with no record) still show as 0; windows with no start (`date.min`) do not widen the series.

The operators are also in `RELATIVE_DATE_OPERATOR_CHOICES` (models.py), which `ComponentCriteria.operator` appends to `OPERATOR_CHOICES`.

`DashboardFieldValueWidgetView` (`dashboard:get_condition_value_widget`, a subclass of the generic `GetFieldValueWidgetView`) is what the form's condition rows post to instead of `generics:get_field_value_widget`, so other pages are unaffected. It inserts the window options before `isnull` in the operator list of date fields (detected by `this_fiscal_year`), renders no value input and hides the value cell for a window operator, and rewrites the operator select's refetch URL to itself for every field.

### Current User

For a field that points to the user model, the value box offers **Current User** (the view puts `(CURRENT_USER, "Current User")` first in the multi-select). The stored value is the marker `CURRENT_USER = "__me__"` (several values are comma-joined, so `__me__,7` works).

- `resolve_current_user(value)` swaps the marker for the signed-in user's id, read from the thread-local request. With no authenticated user it becomes `"0"`, an id nobody has, so a component meant for "my" records never falls back to everyone's.
- `with_current_user(conditions)` returns a list of copies (`copy.copy`) with resolved values, so the saved rows are not modified. It is called by `apply_component_conditions` and `component_filter_rows`, so counts and the list links both use the viewer's id.

One component therefore shows each viewer their own records (for example "Owner is Current User").

### List links

Every KPI, bar and slice links to the list page filtered the same way the component counted:

- `component_filter_rows(conditions)` -> `(field, operator, value, join)` rows; skipped rows are left out, `equals` becomes `exact`, and a date window becomes `between` its dates (the list page has no such operator).
- `component_filter_url(section_info, conditions, extra_conditions=None)` -> list URL. `extra_conditions` are `(field, operator, value)` rows that must also match (the clicked group); they go last so they apply to everything before them. A `None` value goes out as `"None"`. `between` rows send `start_value` / `end_value`, matched to rows by position, and a `logic` parameter per row is added only when some row is OR.
- Home cards use `filtered_list_url(model_class, conditions, extra_params=None, any_of=None)` (see [default_dashboard_generator.md](default_dashboard_generator.md)).

---

## Groupings

`grouping_field` on a chart can be:

| Stored value | Meaning | Helpers |
|--------------|---------|---------|
| `field` | one bar or slice per value (also a relation) | `get_displayable_field_choices` |
| `stage__stage_type` | a choice or boolean of a related record | `get_related_field_choices(..., _is_choice_or_boolean)` |
| `close_date:month` | a date grouped by `week`, `month`, `quarter` or `year` | `get_date_bucket_choices`, `parse_date_bucket(model, value)` -> `(field, period)` |
| `amount:range` | a number grouped into ranges | `get_number_range_choices`, `parse_number_range(model, value)` -> field name |

All extra groupings are added by `get_extra_grouping_choices(model)` (date buckets + number ranges + related choices). A module can add more through `get_extra_choices(model, "grouping")`. Date and number groupings are not used when a two-grouping chart type has a secondary grouping.

### Date buckets (`date_bucket_series`, `date_bucket_chart_data`)

`date_bucket_series(queryset, field_name, period, aggregate, since=None, until=None)` returns `[{"label", "value", "start", "end"}]` oldest first:

- The periods follow the user's calendar. `bucket_bounds(day, period)` asks `get_datetime_formatter().period_bounds` for the inclusive first and last day of the week, month, quarter or year holding `day` (falling back to the Gregorian `DateTimeFormatter` when the formatter has none); `_bucket_start` is its first element. With the Jalali calendar a month is a Shamsi month, a week runs Saturday to Friday, and quarters and years are Shamsi ones (see [datetime.md](../generics/formatting/datetime.md#override-hooks--periods)).
- Two paths. When the user's calendar cuts the period like the Gregorian one (`_uses_calendar_buckets` is false), the database truncates with `TruncWeek` / `TruncMonth` / `TruncQuarter` / `TruncYear`, the same query and result as before. Otherwise (Jalali) `_calendar_bucket_totals` finds the first and last date with one aggregate, builds the periods with `bucket_bounds`, puts every record in its period with one `Case`/`When` annotation and takes the aggregate per period in the database (`Avg`, `Min` and `Max` cannot be put together from per-day values). Records with no date are left out on both paths.
- Every period between the first and last is present (0 when empty), and `since`/`until` widen the range. Returns `[]` when there is nothing and no `since`+`until` pair. Each entry's `start` and `end` are the real bounds of its period.
- Labels come from the first day of the period (`_bucket_label`) through `format_chart_date` / `format_chart_quarter`: week `"%d %b"`, month `"%b %Y"`, quarter `"Q1 2026"`, year `"%Y"`, so a Jalali user gets Shamsi month names, quarters and years. See "Date labels" below.
- `date_bucket_chart_data` links each period to the list filtered by `field between start,end` plus the component's conditions, and labels the axis `"<Verbose Name> (<Period>)"` in the user's language (`get_grouping_label`).

#### Date labels (`dashboard/utils.py`)

- `format_chart_date(value, fmt)` formats a date with a caller-chosen `strftime` pattern through `format_date_pattern` (`horilla/contrib/utils/methods.py`), so the Jalali extension applies when active and the text is plain `strftime` otherwise. `format_datetime_value` is not used because it always applies the saved date format of the user or company (for example `18-12-2026`), while chart axes and descriptions need a short layout such as `Dec 2026` or `18 Dec`.
- `format_chart_quarter(value)` gives `"Q<n> <year>"`: the month and the year are read back from the formatter so a Jalali user gets the Jalali quarter and year (`Q3 1405`) and not the Gregorian year. The quarter steps of the cumulative target series use it.
- The weekly (`%d %b`) and monthly (`%b %Y`) steps of the cumulative target series use `format_chart_date`. The Won Revenue by Month chart (`horilla_crm/opportunities/dashboard.py`) is a `date_bucket_series` by month.

### Number ranges (`number_range_chart_data`)

Up to `bands=5` equal ranges between the lowest and highest value, with a round width (1, 2, 5 or 10 times a power of ten). Each range is a `Case/When` on `field >= low, field < high` and links through `(field, "gte", low)` and `(field, "lt", high)`. Labels use `format_compact_number` (`"1K - 2K"`). Returns `None` when no record has a value. Axis label `"<Verbose Name> (Range)"`.

### Aggregation

`metric_aggregate(metric)` maps `sum__field`, `average__field`, `min__field`, `max__field` to `Sum`, `Avg`, `Min`, `Max`; anything else is `Count("id")`. `component_aggregate(component)` is `metric_aggregate(component.y_axis_metric_type)`. `get_metric_choices(model, extra_fields=())` offers "Count of records" plus the four aggregations for every numeric field.

### Names of groupings and groups

- `get_grouping_label(model, grouping_field)` is what a chart calls its grouping (`labelField`, `x_axis_label`): the field's verbose name in the user's language, `"Close Date (Month)"`, `"Amount (Range)"` or `"Stage - Stage Type"`, as the form offers it. `get_field_label` does the same for a plain field and `get_metric_label` for `"Sum of Amount"`.
- `group_text(value)` is the text of a group without a name of its own: `None`, `True` and `False` translated, a date in the user's calendar.
- A relation whose model has no `name` (users) is grouped by id and shown by `str(record)`, as the first or the second grouping.

---

## Row Limit

`row_limit` (optional integer >= 1):

- **Chart ("Top N")**: the grouped queryset is ordered by `-value` and cut to N, so the highest groups are kept, biggest first (`DashboardComponentChartView.get_chart_data`; the report-less `dashboard_helper.get_chart_data` does the same).
- **Table**: the first N rows of the current order (saved Sort By, or the column the user clicked) are taken as primary keys and the table is filtered to them, then paginated by 10 as usual.
- It is hidden and cleared for KPIs.

## Table Sort By

For a table the `grouping_field` holds the default order as `<field>:<asc|desc>`. `get_sort_choices(model)` offers each plain number, date, `CharField` and `EmailField` column both ways ("Annual Revenue (Descending)"); `parse_sort(model, value)` returns `(field, direction)` or `None`. A clicked column header (`?sort=`) wins over the saved order; the saved order is applied before the row limit.

## Table columns

`get_column_choices(model)` = groupable columns + the model's **number fields** (not `id`, no relations) + the columns a module registered with [`register_table_extras`](table_extras.md). `filter_company_column` hides Company unless "show all companies" is on in the session (a saved Company column stays). Virtual fields with `show_in_detail` are accepted as columns, and an extra column that is a model method (a review's `record`) is labelled from its registration.

---

## Funnel on a stage field

A `funnel` chart whose grouping field points at a stage model (`is_stage_field`: the related model has `stage_type` and `order`) counts the records that **reached** each stage, like the home Deals by Stage chart, using `stage_reach_counts(queryset, stage_field, value_field=None, include_lost=False)` in [funnel.py](../../../../horilla/contrib/dashboard/funnel.py) (moved here from `horilla_crm/funnel.py`). A record counts at every open stage up to the highest it ever held (from the audit log, `LogEntry` updates), won records count at every open stage, lost records at least the first stage; won and lost stages count only records currently in them; lost stages are left out unless `include_lost`. Stages with the same name across companies are merged. A Sum Y-axis (`sum__field`) sums that field, otherwise it counts. Each stage links to the list filtered on all merged stage ids. Other chart types count each stage on its own.

## Divide By

For `column`, `bar`, `line` and `area` charts, `divide_by` points at another chart component of the **same dashboard**. `DashboardComponentChartView.get_ratio_data` builds both charts (with `divide_by` cleared on copies, so only one division happens) and `ratio_chart_data(numerator, divisor, numerator_name, divisor_name)` divides group by group:

- Groups are matched by label; a group the divisor lacks or has 0 for is left out.
- Values are rounded to 2 decimals and sorted biggest first; links come from the numerator.
- Returns `None` when either chart has no labels or nothing is left.
- The axis label is `"<name> ÷ <divisor name>"`.
- A component with a target chart type is handled before the ratio check, so Divide By is ignored there (the form only offers it for the four plain types).

Example: "Won revenue by Account" divided by "Spend by Account" gives revenue per unit of spend for each account.

## Other behaviour

- Components (charts, KPIs, tables) leave out records waiting for approval or review (`hide_pending_records`), like the lists. Records come from `get_component_queryset(user, model)`, so a model with `own_records` is restricted to the user's own.
- The condition text shown under a chart joins rows with their `get_logical_operator_display()` ("AND"/"OR") from the second row on.
- Choice labels and relation names are converted for display; a `None` group key shows as `"None"` in the user's language.
- Charts are drawn through `EChartsConfig.whenPageReady(draw)` (`horilla_charts.js`), which waits for Django's JavaScript catalogue and the page's font. Texts the charts add themselves ("Total", "Click to view details") are translated in `horilla/locale/<lang>/LC_MESSAGES/djangojs.po`.
