# CRM home dashboard components (`dashboard.py`, `registration.py`)

Each CRM app that has tiles on the home dashboards ships a `dashboard.py`. It appends one dict to `DefaultDashboardGenerator.extra_models` and the generator builds the KPI cards, charts and tables from it. The generator itself, the scope rules and the component form are documented under [horilla/contrib/dashboard](../horilla/contrib/dashboard/dashboard.md) ([default_dashboard_generator.md](../horilla/contrib/dashboard/default_dashboard_generator.md), [target_charts.md](../horilla/contrib/dashboard/target_charts.md), [conditions_and_groupings.md](../horilla/contrib/dashboard/conditions_and_groupings.md), [table_extras.md](../horilla/contrib/dashboard/table_extras.md)). This page is what the CRM apps contribute and what changed for them in v1.20.0.

Files: `horilla_crm/{accounts,campaigns,contacts,forecast,leads,opportunities}/dashboard.py`, and `registration.py` of `forecast` (the `dashboard_component` feature).

---

## Which dashboards a component appears on (scopes)

Introduced by `e7fdab2ff`. The home page has three dashboards: **Admin**, **Manager** and **My**. Before, My Dashboard took its components from one list (`DefaultDashboardGenerator.my_components`, kept in `opportunities/dashboard.py`). That list is gone. Now each component says where it is shown:

| Rule | Effect |
|------|--------|
| A KPI, chart or table dict returns `"scopes": [...]` | Shown only on those dashboards. |
| No `scopes` | `TEAM_SCOPES`: Admin and Manager only. My shows only what is shared with it. |
| `SHARED_SCOPES` (import from `horilla.contrib.dashboard.utils`) | All three dashboards. |
| A registration (the `extra_models` dict) sets `"scopes"` | The default for the components of that registration; `["my"]` makes it My-only, `["admin", "manager"]` makes it team-only (this is also what draws the empty card of a chart with no records). |

The generator only builds the components the dashboard shows, and every dashboard lays out the same way: KPI cards, then two charts and a table per row.

### What the CRM apps register (final code)

| App (registration `name`, `order`) | KPI cards | Charts | Tables |
|------------------------------------|-----------|--------|--------|
| Opportunities (`"Opportunities"`, 1) | Open Deals `kpi.open_deals` and Won Deals `kpi.won_deals`, both `SHARED_SCOPES` | Deals by Stage `chart.deals_by_stage` (funnel), Won Revenue by Month `chart.won_revenue_by_month`: team only | Deals Closing in the Next 30 Days `table.deals_closing`, `SHARED_SCOPES` (the Owner column is left out on My) |
| Opportunities, personal (`"Opportunities"`, 1.6, `scopes: ["my"]`) | none | **My Win / Loss** `chart.my_win_loss` (donut) | none |
| Forecast (`"Forecast"`, 1.5, `always_chart: True`) | Commit Deals `kpi.commit_deals`, Best Case Deals `kpi.best_case_deals` (team only) | Target Progress `chart.target_progress` (`SHARED_SCOPES`, gauge, or a `no_target` card), Target vs Achieved, Cumulative Achievement vs Target, Forecast Coverage: team only | none |
| Leads (`"Leads"`, 3) | New Leads (7 Days) `kpi.new_leads`, `SHARED_SCOPES` | Leads by Source `chart.leads_by_source`, Leads by Stage `chart.leads_by_stage` (funnel): team only | Hot Leads `table.hot_leads`: team only (no longer on My) |
| Campaigns (`"Campaigns"`, 4, `scopes: ["admin","manager"]`) | Running Campaigns, Campaign Spend, Expected Campaign Revenue | Actual Return by Campaign Type `chart.campaign_return` | Running campaigns table |
| Accounts (`"Accounts"`, 5, `scopes: ["admin","manager"]`) | none | Top Accounts by Revenue `chart.top_accounts` | none |
| Contacts | none (only `contact_table_fields()` for the component form) | none | none |

The order of the My dashboard changed in v1.20.0: the New Leads card is last among the KPI cards, and charts and tables follow the order of their registrations. The `chart_descriptions` and `scopes` keys of the accounts and campaigns registrations were only reordered in `e7fdab2ff`, with no change in behaviour.

### My Win / Loss (`create_my_win_loss_chart`, `opportunities/dashboard.py`)

```python
counts = {row["stage__stage_type"]: row["total"]
          for row in queryset.filter(stage__stage_type__in=["won", "lost"])
                             .values("stage__stage_type").annotate(total=Count("id"))}
won, lost = counts.get("won", 0), counts.get("lost", 0)
if not won + lost:
    return None
```

- Returns a `donut` titled **My Win / Loss** with labels `Won`, `Lost`, the description `Closed deals: N% won` (`round(won / (won + lost) * 100)`) and `labelField` "Closed deals".
- Each slice links to `self.list_url(model, [("stage", "exact", stage_ids(model, "won" | "lost"))])`; on My, `list_url` also filters by the viewer's own records.
- With no closed deals the function returns `None` (no card content). It is registered for `["my"]` only, so Admin and Manager are unchanged.

---

## Links that open what the card counted

`1fe240f76` made every home link go through `DefaultDashboardGenerator.list_url`, and the CRM dashboards no longer carry their own `urlencode` copies (accounts, campaigns, leads, opportunities, forecast).

- On **My** Dashboard `list_url` also filters by owner, matching any of the model's owner fields (`OWNER_FIELDS`), like the count does. Admin and Manager links are unchanged. `filtered_list_url(..., any_of=...)` joins those rows with OR and the usual conditions with AND.
- `stage_ids(model_class, stage_type)` moved into `horilla.contrib.dashboard.utils` and replaces `_won_stage_ids` (forecast) and `_stage_ids` (opportunities). It returns a comma-separated list of stage ids for a **Stage** filter, because the list's filter form knows the model's own fields but not `stage__stage_type`.
- **Commit Deals / Best Case Deals** (`forecast/dashboard.py`): `1fe240f76` first added the open stages to the link; `f314ab076` then removed the stage filter from both the count and the link, because `forecast_category` of `commit` and `best_case` is only ever set on open deals. The card is `in_window.filter(forecast_category=category).count()` with `close_date` between the current period's start and end; the link filters `forecast_category` `exact` plus `close_date` `between`. A test (`test_kpi_links_filter_only_by_what_the_card_counts`, in `forecast/tests/tests.py`) pins the link rows.
- **New Leads (7 Days)** counts by the local date: `created_at__date__gte=timezone.localdate() - timedelta(days=7)`, so it matches the 7 days it names.
- A chart, card or table that raises is logged with its model and left out (`_collect`), instead of taking the page down. `forecast` sets `always_chart` so its target charts are built even when the user has no deals. Charts are no longer cut to the first 8 registrations.
- The lead chart builders now use `logger.exception(...)` instead of `print`.
- Home pages follow the company the user switched to (`get_active_company`), not the profile company.

The funnel behind **Deals by Stage** and **Leads by Stage** (`stage_reach_counts`) moved from `horilla_crm/funnel.py` to `horilla/contrib/dashboard/funnel.py` (`f314ab076`; `horilla_crm/funnel.py` no longer exists). `leads/dashboard.py` and `opportunities/dashboard.py` import it from there. Details of the counting: [lead_stages.md](leads/lead_stages.md#dashboard-funnel-horillacontribdashboardfunnelpy).

---

## Forecast: target provider for target charts (`forecast/dashboard.py`)

`f314ab076` added four target chart types for custom components (Gauge, Clustered Column, Multi Line, Stacked Target; see [target_charts.md](../horilla/contrib/dashboard/target_charts.md)). A model supplies its own targets by registering a provider; the forecast app registers one for **Opportunity**:

```python
def forecast_target(user):
    start, end, label, period = _forecast_window()
    basis = _basis(SimpleNamespace(user=user, scope="admin"), period)
    totals = {row["assigned_to"]: row["total"]
              for row in basis.targets.values("assigned_to").annotate(total=Sum("target_amount"))
              if row["total"]}
    return Target(total=basis.target, start=start, end=end, label=label, by_owner=totals)

register_target_provider(Opportunity, forecast_target)
```

- **Window**: `_forecast_window()` is the `Period` that contains today (current one first), else the current quarter of the user's calendar (`Q<n> <year>` from `format_chart_quarter`, no period, so no targets).
- **Date labels**: the date range of the chart descriptions and the step labels use `format_chart_date` / `format_chart_quarter`, so they follow the user's calendar. A period named after its own start month (`"December 2026"`) is rebuilt from its start date by `_period_label` when it is a whole month of the user's calendar, and otherwise reads as its first and last day (`10 آذر 1405 – 10 دی 1405`), so the description and the Forecast Coverage category follow the language and calendar; any other period name is kept as stored.
- **Steps (`_buckets(start, end)`)** of Forecast Coverage and Cumulative Achievement: one step per month of the user's calendar (`bucket_bounds(cursor, "month")`, a Shamsi month for Jalali users, cut at the window edges, labelled `%b %Y` of the month's first day); three or more months give monthly steps, a shorter window gives weekly steps labelled by their last day (`%d %b`), at most `MAX_POINTS`. The window itself is still the Gregorian period saved in the forecast settings, so the first and last Shamsi month of a chart can be cut at its edges.
- **Which forecast type**: targets of different types would count one quota twice, so `_basis` follows one `ForecastType`: the first of `KIND_ORDER` that has a target in scope (`target.forcasts_type__forecast_type`, lowest forecast type id within that kind). Without any target the basis measures deals by `amount`, every category included, no conditions.
- **Scope**: `scope="admin"` is passed on purpose, so the permission rules decide: `get_forecast_owner_scope(user)` (everyone, or the user and their team). `by_owner` maps `assigned_to` ids to their summed `target_amount`, which is what the Clustered Column chart pairs with each owner's value.
- Without a target (`total <= 0`) there is no chart.
- A component on another model, or an Opportunity component that wants a different total, can set a **Target Field** (`target_metric`, `e20ed0569`), which replaces the provider's total. The CRM apps do not register other providers; for example a Campaign component can set Target Field to the budget (`Budget Cost`) to draw Actual Cost against it.
- **Target Progress** (gauge, `create_target_progress_chart`) uses the same `_basis` and is the one forecast chart shared with My (`SHARED_SCOPES`); on My `_basis` uses only the viewer's own target.
- `forecast/registration.py` registers `ForecastTarget` for the `dashboard_component` feature, so a target (who, which period, how much) can be summed, grouped and listed in a component ("Targets by Owner" next to what each owner closed). Registered in the same file for `ForecastType`: `import_data`, `export_data`.

---

## What did not change for the CRM apps

`870d19e34` (Current User condition, number columns, `register_table_extras`), `4c5638903` (date windows, **Divide By**) and `e20ed0569` (Target Field) changed only `horilla/contrib/dashboard` and the approvals/reviews dashboards. No CRM `dashboard.py` or `registration.py` changed in them. They still apply to CRM models through the component form: a Lead or Opportunity component can use the **Owner is Current User** condition, number fields as table columns, window operators such as Next 7 Days, and the Target Field.

## Tests

The dashboard tests live in `horilla/contrib/dashboard/tests/`; the forecast dashboard card tests (`ForecastDashboardCardsTests` and friends) are in `horilla_crm/forecast/tests/tests.py`. See [tests.md](tests.md).

## Related documentation

- [Dashboard app](../horilla/contrib/dashboard/dashboard.md)
- [Report types of the CRM apps](crm_report_types.md)
- [Forecast type tab](forecast/forecast_type_tab.md)
- [Lead stages: dashboard funnel](leads/lead_stages.md#dashboard-funnel-horillacontribdashboardfunnelpy)
