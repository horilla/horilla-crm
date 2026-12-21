# Forecast type tab (`horilla_crm.forecast.views.core`)

The **Forecast** page (`forecast:forecast_view`) shows one tab per active forecast type. Each tab is the period table: targets, achievement and the four forecast figures per period, per role and per user, with trend arrows, a deals popup and a Chart Analysis popup. Targets themselves are managed in [forecast_target.md](forecast_target.md).

> Redesigned in v1.20.0 (commit `263d0c53f`): Group By layout, current fiscal quarter default, Currency Management amounts, trends on role rows, role clicks open deals. This page describes the final code.

---

## View inventory (`views/core/`)

| View | URL name | File | Purpose |
|------|----------|------|---------|
| `ForecastView` | `forecast_view` | `dashboard.py` | Page shell (`forecast_view.html`); `activate_company.html` empty state when there is no active company |
| `ForecastNavbarView` | `forecast_navbar_view` | `dashboard.py` | Filters: fiscal year, beginning and ending period, user. Fills the default period range |
| `ForecastTabView` | `forecast_tab_view` | `dashboard.py` | One tab per active forecast type of the company |
| `ForecastTypeTabView` | `forecast_type_tab_view` (`<int:pk>`) | `type_tab.py` | The table of one forecast type |
| `ForecastRoleUsersView` | `forecast_role_users` | `type_tab.py` | One page (10 users, `USERS_PER_PAGE`) of the users of a role in one period, inserted under the role strip |
| `ForecastChartsModalView` | `forecast_charts_modal` | `type_tab.py` | Chart Analysis popup |
| `ForecastOpportunitiesView` | `forecast_opportunities` (`<forecast_id>/<opportunity_type>/`) | `opportunities.py` | Deals popup behind a figure |

Shared logic lives in two mixins: `ForecastTypeTabMixin` (`mixins.py`: data loading, previous period) and `ForecastTypeTabHelpersMixin` (`helpers.py`: trends, role rows, aggregates). All of these need `opportunities.view_opportunity` or `opportunities.view_own_opportunity` and an HTMX request.

### Scope

`resolve_forecast_scope(user, user_id)` returns `(owner_ids, user_id, allowed)`. `owner_ids is None` means everyone (view all); otherwise it is the user plus subordinate roles (view own). A view-own user with a team and no chosen user sees the combined team; with no team the table defaults to their own forecast (`request.GET["user_id"]` is set). A `user_id` outside the hierarchy is refused with `403.html` (or falls back to the default in the navbar). "My Team" is offered only when there is more than one owner id.

---

## Default period: the current fiscal quarter

Before v1.20.0 both the filter and the table opened on the whole fiscal year. Now:

1. **`ForecastNavbarView`**: when the request has no `beginning_period_id` or no `ending_period_id`, it looks at the periods of the selected fiscal year. If one `is_current`, the range becomes **the first through the last period of that period's quarter** (`quarter_id`). With no current period it falls back to the first and last period of the fiscal year (an id the user did pick is kept).
2. **`ForecastTypeTabView`** calls `get_forecast_data(..., current_quarter_default=True)`. Without an explicit range, `ForecastTypeTabMixin.get_forecast_data` takes the periods of the fiscal year and, when `current_quarter_default` and a current period exists, keeps only the periods of its quarter. Without a current period the table shows the whole year as before.
3. With an explicit range, `get_forecast_data` builds a contiguous list of periods between the two ids across fiscal years.

`ForecastChartsModalView` does **not** pass `current_quarter_default`: without a range in the request its chart covers all periods of the fiscal year. The table's Chart Analysis button forwards `beginning_period_id` / `ending_period_id` only when they are in the page URL.

### Dates in the user's calendar

The month and year of the begin and end periods in `forecast_navbar.html` (the header button and both dropdowns) use the `month_year` filter instead of `|date:"M Y"`, so a Jalali user sees Shamsi months. The date a role target was set (`forecast_target/role_targets_section.html`) uses `short_date`. Both are in [date_time_filters.md](../../horilla/contrib/generics/templatetags/horilla_tags/date_time_filters.md). The dashboard charts of the forecast app (`forecast/dashboard.py`) are described in [dashboard_registration.md](../dashboard_registration.md).

### Previous period for trends

`ForecastTypeTabMixin.get_previous_period(periods_qs, first_period)` returns the period right before the first period shown, **across fiscal years** (ordered by fiscal year start date, then `period_number`), or `None`. The first period shown is compared with it even when it is outside the filter, which the quarter default makes common.

To keep this free, `get_forecast_data` builds one extended queryset `_fq_ext` (`Forecast.all_objects` for the type, company and owner scope, filtered with `period_id__in = displayed periods + previous period`) and uses it for the single-user rows, the per-period aggregates, the per-role sums (`owner__role_id` grouping) and the paginated user rows. `trend_periods = [previous] + periods`. So the previous period is read in the **same queries** as the periods shown and adds none. Each period's trend baseline is `_previous_of[period.id]`: the period before it in the list, or the extra previous period for the first one.

---

## The table (`forecast_type_table.html`)

Laid out like the Group By screens:

```
header row:  Role / User | Target | Achievement | Gap | Closed | Commit Forecast | Best Case | Open Pipeline | (chevron)
Total row    (only when more than one period)   "Total (N Periods)"
  Period card (forecast_period_group.html): header row carries the period totals
    Role strip (forecast_role_row.html):      team totals, nested by depth
      User rows (forecast_user_row.html):     one user's own figures
```

- **Expand All / Collapse All** (hidden when a single user is chosen) call `gbExpandAll(true|false)` and open or close every level, loading the users of each role.
- **Period card**: count badge, period label (`forecast_period_label.html`: `Period <n>` for standard fiscal years, else the period name, plus a **Current** badge), start and end dates in the user's format, chevron. Roles of an **open** period start open. Open rules (`forecast_type_table.html`): a single period shows it open with its users shown (`period_open=True users_open=True`); several periods open the current one (`forecast.period.is_current`) and, when a single user is chosen (`request.GET.user_id`), all of them; other periods start closed.
- **Role strip** (`build_period_role_rows`): indented by `depth`; "N in team" (`user_count`) with a help icon that reads `Own target: X + Team below: Y` (`own_target`, `below_target = target - own_target`) when the role has roles below it (`has_children`); a red pill `Role target <total> · now <current>` when the role total that was entered no longer matches what the targets add up to (`role_target.matches` false); a **N users** pill (`own_users`) that shows or hides just that role's own users. The users are fetched the first time the role opens (`hx-get` `forecast_role_users`, trigger `gbload once`, swap `afterend`), 10 per page, the last row loading the next page on intersect.
- **User row**: avatar (`owner.get_avatar`), full name or username. When there are no role rows (a single role in scope), the period lists users directly, paginated by the period (infinite scroll with a "Loading more users for ..." row). A manager sees their own role and the roles below, not peers or the roles above ([forecast_target.md](forecast_target.md#bulk-creation-flow)).
- A user's icon lines up under the role name: `ForecastRoleUsersView` sets the `indent_style` to `padding-inline-start: calc(1rem + {depth} * 1.25rem + 2rem)`.
- The group state is browser-side JavaScript (`gbRefresh`, `gbOpenGroup`, `gbToggle`, `gbToggleUsers`, `gbExpandAll`). Performance: page listeners are bound **once** (`window.gbListenersBound`) instead of on every reload, and refreshes that arrive together (Expand All loads many pages) are merged into one per animation frame (`gbRefreshSoon`).

### Cells (`forecast_row_cells.html`, `forecast_measure_cell.html`)

Seven figures per row, shared by the total, period, role and user rows.

| Cell | Rule |
|------|------|
| **Target** | A dash when the target is 0; otherwise whole number with the exact amount on hover (`forecast_amount ... precise=True`) |
| **Achievement** | One line: a bar and a percent. Dash when there is no target. Colour by `performance_percentage`: **red under 50%**, **amber (`bg-warning`) from 50% to 99%**, **green at 100% and above**. The percent shows `100%` for any figure above target (`pct >= 100`) and the bar width is capped at 100. Hover: `actual / target` |
| **Gap** | Dash when no target. `gap > 0`: the amount short, hover shows exact amount and `gap_percentage`. `gap < 0` (above target): green `+<amount over>` with hover "Over target". `gap == 0`: `0` |
| **Closed, Commit Forecast, Best Case, Open Pipeline** | A dash when 0. Otherwise a button that opens the deals popup (when the row has a `link_id`) and a fixed-width slot (`w-3`) with an up or down arrow, so numbers align whether or not there is one. The tooltip is the change text |

Rows that are not clickable (no `link_id`) show a plain number. The deals link carries `forecast_type_id`, `fiscal_year_id` (for the total row, or when the request has it), `user_id` (a single user) and, for a role row, `role_id`.

### Trends on role rows

Before, only period rows had arrows. `ForecastTypeTabHelpersMixin.set_role_trends(row, node, totals, role_sums, previous_period, suffix, is_quantity_based, currency)` gives a role row the same arrows: for each of `closed`, `commit`, `best_case`, `pipeline` it compares the role's team total with the sum of that measure for every role id in `node["subtree_ids"]` in the previous period (`role_sums[(previous_period.id, role_id)]`), and sets `<measure>_trend` (`calculate_trend_direction`: `"up"`, `"down"` or `None` when equal) and `<measure>_change_text` (`format_change_text`). `build_period_role_rows(..., previous_period=None)` calls it only when a previous period exists. A period group also gets `team_size` (users in its top roles, `parent_role_id is None`) for its count badge.

### Change text and amounts

`format_change_text(current, previous, period_name, is_quantity_based, currency)` returns:

- `"No change from <period>"` when equal;
- `"Increased by <amount> from <period>"` / `"Decreased by ..."` otherwise, where `<amount>` is `"<n> deals"` for quantity forecasts, or the **default currency** from Currency Management: `MultipleCurrency.get_default_currency(company).display_with_symbol(change, user=request.user)` (decimal places, rounding, code or symbol, symbol position, and the viewing user's number format). Without a default currency it falls back to `"{change:,.0f} {company currency or USD}"`.

---

## Amounts: Currency Management (`templatetags/forecast_filters.py`)

Forecast amounts are stored in the company's default currency, so the table shows them with that currency instead of repeating a code in every cell.

| Tag / filter | Behaviour |
|--------------|-----------|
| `get_attr` (filter) | `getattr(obj, name, "")`, e.g. `row\|get_attr:"closed_trend"` |
| `measure` (filter) | `row\|measure:"closed"` gives `closed_quantity` for a quantity-based type (`row.forecast_type.is_quantity_based`) and `closed_amount` otherwise; missing or empty counts as `0` |
| `forecast_currency_label` (tag) | The unit for headers: `context["default_currency"].get_display_label()` (code, or symbol when the company chose symbols); falls back to `context["currency_symbol"]` |
| `forecast_amount value row absolute precise` (tag) | Formats a figure. Quantity types: `"<n> deals"`. No default currency: plain `floatformat(value, "0g")`. `precise=True`: `currency.display_with_symbol(value, user=user)` (used for hover text). Default: rounds to a whole number (`ROUND_HALF_UP`), formats with `currency.format_amount(rounded, user=user)`, strips the decimal part (`text[:-(places+1)]`, so any decimal separator works) and places the label: after the number when the company's `currency_symbol_position` is `after`; before it glued (`₹100`) when the label is only currency symbols (Unicode category `Sc`); otherwise before it with a space (`INR 100`). `absolute=True` drops the sign (gaps shown as "over target") |

`_money_parts(context, currency)` computes `(label, after, glued, places)` **once per currency per request** and keeps it on `request._forecast_money_parts` (each included template renders in an isolated state, so the render context would forget it between cells). The deals popup totals (`forecast_opportunities_modal_content.html`) and Chart Analysis amounts use the same format.

---

## Deals popup (`ForecastOpportunitiesView`)

`forecast_opportunities/<forecast_id>/<opportunity_type>/`: `forecast_id` is a `Forecast` id, `period_<id>` (an aggregated period row), or `total`. `opportunity_type` is `closed`, `committed`, `best_case` or `open_pipeline`; the popup has one tab each (**Closed**, **Committed**, **Best Case**, **Open Pipeline**) and one list per tab.

Changes in v1.20.0:

- **Role rows open their deals.** `?role_id=<id>` filters the deals to owners in that role **and every role below it**. `get_role_owner_ids(role_id)` builds the child map from `Role.objects.values_list("id", "parent_role_id")`, walks the subtree with a stack and a visited set, and returns active users with `role_id__in` the subtree. `role_id=none` means active users with no role. A value that is neither `none` nor all digits returns no users (an empty list). The filter is `queryset.filter(owner_id__in=...)` in `get_base_opportunity_queryset`, so a role row's popup lists exactly what the row's figures add up.
- **Periods are looked up by their own fiscal year.** `get_forecast_object` used to restrict `period_<id>` and `Forecast` ids to the *current* fiscal year (`FiscalYearInstance ... is_current`), so a range running into the next fiscal year opened empty deals. It now does `get_object_or_404(Period, id=period_id)` and `get_object_or_404(Forecast, id=forecast_id)`.
- **Best Case is its own category.** The tab used `forecast_category__in=["best_case", "commit"]`; it is now `forecast_category="best_case", stage__stage_type="open"`, like the **Best Case** column. Commit deals are listed under **Committed**, so the two lists never overlap.
- Totals in the popup are shown in the default currency.

---

## Chart Analysis (`ForecastChartsModalView`, `forecast_chart_modal.js`)

All charts are drawn by Horilla's chart library (`EChartsConfig` in `horilla_charts.js`), the same one the dashboards use.

| Chart | Several periods | One period |
|-------|-----------------|------------|
| Forecast vs Actual | `clustered_column`: target next to actual, per period | same |
| Trend | `multi_line`: target (dashed) and actual over the periods | `stacked_target`: what is in hand stacked against the target (a line says nothing for one point) |
| Forecast Category | `stacked_vertical`: closed, commit, best case and pipeline per period (with the stacked dual-legend toggle) | `donut`: the category share of a whole |

The view sums the period figures in one query (`Forecast.all_objects ... values("period_id").annotate(Sum(...))`, active owners only, narrowed by `owner_ids` and `user_id`) and passes `get_forecast_chart_data(...)` plus `currency_symbol`. If no forecast type or fiscal year is given, or the type is inactive, it returns `forecast_chart_data = None` and `currency_symbol = "USD"`. The modal box widens to `!max-w-[90vw]` / `800px` / `1100px`.

---

## Forecast type conditions (`ForecastCalculator.build_single_condition_query`)

A forecast type's conditions decide which deals count. The condition form now stores the shared Django-lookup operator names, so `forecast/utils.py` maps them first:

```python
operator = {"exact": "equals", "ne": "not_equals",
            "isnull": "is_empty", "isnotnull": "is_not_empty"}.get(operator, operator)
```

Before this alias, a condition saved with `ne` fell through to the default `Q(**{field: value})` and **matched** the value instead of excluding it. `not_equals` and `not_contains` return `~Q(...)`; `is_empty` is `isnull=True` or `""`; `is_not_empty` is its negation. Extension fields (custom fields) are still resolved first by `get_extension_condition_q`.

This is the "Not Equals" operator added to the shared condition lists in `95a1c786d` (see [below](#not-equals-in-lead-opportunity-and-forecast-conditions)).

### Not Equals in lead, opportunity and forecast conditions

`95a1c786d` added `("ne", "Not Equals")` to `OPERATOR_CHOICES` in `horilla/contrib/generics/filters.py` for number, float, decimal, date, datetime, boolean, choice, foreign key and "other" fields. Effect on the CRM apps:

| Consumer | Behaviour |
|----------|-----------|
| List filters (Leads, Opportunities, Accounts, ...) | `Not Equals` on a **choice or foreign key** field excludes **every** selected value (`~Q(field__in=[...])`, the comma-separated list is split) and does nothing when no value is chosen; on date-time with a date only it excludes the whole day (`~Q(field__date=...)`). So "Stage is not Won" or "Amount is not 0" can be written |
| Forecast type conditions | `ne` is mapped to `not_equals` and applied as `~Q(field=value)` (above). Unlike list filters it does **not** split a comma-separated value, so a multi-value choice/foreign key condition is passed to the lookup as one value |
| Scoring rules | `ne` was already mapped (`normalize_scoring_operator`: `ne` -> `not_equals`), see [scoring_rule.md](../scoring_rules/scoring_rule.md#operators-and-logical-joins) |
| Lead assignment rules | `compare()` in `leads/assignment/evaluation.py` already handled `ne` as plain string inequality of the normalised values (a foreign key compares by pk string); it does not split multiple values. See [assignment_rule.md](../leads/assignment_rule.md) |
| Automations, approvals, reviews, workflows | Date and date-time `ne` is the opposite of `exact`, same date parsing (outside the CRM) |

---

## Edge cases

- **Malformed forecast type id on the target help text**: see [forecast_target.md](forecast_target.md#target-help-text) (`UpdateTargetHelpTextView` catches `ValueError` and `OverflowError`).
- **Forecast type missing or inactive** on a tab request: `ForecastTypeTabView.get_context_data` adds an error message and `get()` answers `ScriptResponse(reload=True)`.
- **No periods in range**: the table shows "No forecast data available for this period".
- **Fiscal year refresh**: tab and navbar run `FiscalYearService.check_and_update_fiscal_years(company)` at most once per 10 minutes per company (cache key `fy_check_<company id>`); `ensure_forecasts_exist` is rechecked every 5 minutes.
- **Quantity types** show `"<n> deals"` everywhere; their trend text uses `"<n> deals"` too.

## Related documentation

- [Forecast targets](forecast_target.md)
- [Dashboard registrations (forecast target provider, Target Progress)](../dashboard_registration.md)
- [Report types: Forecast and historical forecast](../crm_report_types.md)
- [Tests](../tests.md)
