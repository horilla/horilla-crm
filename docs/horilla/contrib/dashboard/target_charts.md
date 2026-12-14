# Dashboard target charts (`dashboard/target_charts.py`)

Four chart types draw a component's value against a target. Source: [target_charts.py](../../../../horilla/contrib/dashboard/target_charts.py). Overview: [dashboard.md](dashboard.md); grouping and condition options: [conditions_and_groupings.md](conditions_and_groupings.md).

`TARGET_CHART_TYPES = ("gauge", "clustered_column", "multi_line", "stacked_target")` (also in `DashboardComponent.CHART_TYPES`).

| Type | What it draws | Needs |
|------|---------------|-------|
| `gauge` | percent of the target reached; text "`X` of `Y` target · `Z` to go" (or "target reached") using `format_compact_number` | nothing to group by (the form hides Grouping Field) |
| `clustered_column` | target and value side by side, per owner (module targets) or per group (Target Field / same total) | for owner targets, a grouping that is a relation to the user model |
| `multi_line` | running total period by period against a pro-rated target line (dashed) | grouping on a date by Week, Month, Quarter or Year (`parse_date_bucket`) |
| `stacked_target` | the component's groups stacked in one column with a target line | a grouping, like a column chart |

Without a target there is **no chart** (`target_chart_data` returns `None`), and a type that lacks what it needs returns `None` as well.

---

## Where the target comes from

`target_chart_data(component, queryset, conditions, user, plain_chart)`:

1. If `component.target_metric` is set (the **Target Field**, for example `sum__budget_cost`), `typed = queryset.aggregate(total=metric_aggregate(target_metric))["total"]` over the records the conditions selected; a zero or empty total means no chart. This **replaces** any module target.
2. `get_target(model, user, typed)`: a `typed` value becomes `Target(total=Decimal(typed), label=_("Total"))`; otherwise the model's provider is called with the user. A target with `total <= 0` counts as none.

So every module can use the four types by choosing a Target Field; a module with a provider (Opportunity, from the forecast app) may leave it empty and use its own targets.

### `Target`

```python
@dataclass
class Target:
    total: Decimal
    start: date = None   # a typed target has no period: the chart's own range is used
    end: date = None
    label: str = ""
    by_owner: dict = field(default_factory=dict)   # user pk -> Decimal
```

### Registering a provider

```python
from horilla.contrib.dashboard.target_charts import Target, register_target_provider

def forecast_target(user):
    ...
    return Target(total=basis.target, start=start, end=end, label=label, by_owner=totals)

register_target_provider(Opportunity, forecast_target)
```

`register_target_provider(model, provider)` stores `provider(user) -> Target | None`; `has_target_provider(model)` tells whether the model has one. The only provider in the codebase is [`horilla_crm/forecast/dashboard.py`](../../../../horilla_crm/forecast/dashboard.py) `forecast_target`, which returns the current forecast period's target over the owners the user may see.

---

## Chart behaviour

- **Gauge**: `achieved` is the aggregate of the Y-axis metric over the queryset; percent is `round(achieved / total * 100)`; it links to the component's list.
- **Clustered Column**
  - With `target.by_owner` (module targets by owner): `_clustered` pairs each owner that has a target with their value, biggest values first, at most `component.row_limit or MAX_OWNERS` (10) owners; series are Target (`#cbd5e1`) and Achieved (`#60a5fa`).
  - Without owner targets: `plain_chart()` gives the groups. With a Target Field, the same grouping is measured by the target field (`plain_chart(y_axis_metric_type=target_metric, row_limit=None)`), so each group gets **its own** target total, and the series are named after the fields (`_metric_name`, "Actual Cost" beside "Budget Cost", `Sum of ` prefix removed). Without one, every group is compared with the same total.
- **Multi Line** (`_cumulative`): uses `date_bucket_series` with `since=target.start`, `until=target.end`. The plan line rises evenly from `target.start` (or the first period's start for a typed target) to `target.end` (or the last period's end), reaching the total at the end; periods that have not begun yet have no Achieved point. Each period links to the list from the start up to that period's end. Series are Achieved and "Target (pro-rated)" (`#94a3b8`, `dashed`).
- **Stacked Target** (`_stacked`): the plain grouped chart as one stacked column with `stackedData.target` and `targetLabel`.

The result carries `x_axis_label` and `is_condition_based` like other charts.

## Form rules (`DashboardCreateForm`)

- Target Field (`target_metric`) is shown only for the four types. It becomes a `ChoiceField` of the module's numeric metrics (Sum, Average, Minimum, Maximum of each number field), **without** the plain count. `YAxisMetricFieldChoicesView` reloads it with the module and component type (OOB `select#id_target_metric`, values `target_choices` and `current_target`).
- It is hidden and cleared for other chart types, tables and KPIs.
- `_require_target`: a target chart on a module without a provider and without a Target Field fails with "Pick a target field: this module has no targets of its own".
- `ChartPreviewView` has a sample for each type (`preview_chart.js`).

## Related

- Forecast registers `ForecastTarget` as a `dashboard_component` model, so "Targets by Owner" can sit beside what each owner closed.
- The forecast home registration sets `always_chart` so its target charts build even with no deals (see [default_dashboard_generator.md](default_dashboard_generator.md)).
