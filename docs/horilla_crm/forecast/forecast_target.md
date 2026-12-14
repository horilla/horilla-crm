# Forecast Targets (`horilla_crm.forecast.views.forecast_target`)

## What this module does

Manages **ForecastTarget** records — per-user, per-period targets against a forecast type (e.g. revenue, deal count). The form asks **Set Target For** once: **User**, **Role**, or **Role Hierarchy**. A role target is one total split among the people in that role. The role switch stays in the form as hidden state; the page does not show it. The old "Same Period / Forecast Type / Target for All" switches are gone, together with `ToggleConditionFieldsView` and its URL: the form asks for one period and one forecast type above the rows, and each row holds only a user and a target.

---

## View inventory

| View | Base | Purpose |
|------|------|---------|
| `ForecastTargetView` | `HorillaView` | Main shell; validates `forecast_type` and `period` query params, redirects on invalid values |
| `ForecastTargetFiltersView` | `TemplateView` | HTMX partial — returns dynamic filter dropdowns for forecast type and period |
| `ForecastTargetNavbar` | `HorillaNavView` | Navigation bar with "Set Target" action |
| `ForecastTargetListView` | `HorillaListView` | Filtered and sortable target list |
| `ForecastTargetFormView` | `HorillaSingleFormView` | Create/update. **Set Target For** chooses user rows or a role split. Overrides `form_fields` in `forecast_target_form.html` |
| `ToggleRoleBasedView` | `View` | HTMX partial — filters user dropdown by selected role |
| `UpdateTargetHelpTextView` | `View` | HTMX partial — returns help text for the target field based on `forecast_type`. No longer called by the form (the amount's help is a static help icon); the view and its URL remain |
| `UpdateForecastTarget` | `HorillaSingleFormView` | Inline quick-update of a single target value |
| `ForecastTargetDeleteView` | `HorillaSingleDeleteView` | Delete a forecast target |

---

## Key patterns

### Parameter validation in main view

`ForecastTargetView.get()` validates `forecast_type` and `period` query params against allowed choices. Invalid values result in a redirect to the default forecast target URL rather than a 400 or an empty page.

### Set Target For

The visible control is one `<select name="set_for">`:

| Value | What it saves |
|-------|----------------|
| `user` | One row per user. **+ Add More** adds a row. |
| `role` | One total, divided across the users in the selected role (`is_whole_role`). |
| `below` | One total, divided equally among the users of the **lowest** roles under (and including) the chosen role (`include_below`). A role above them shows the roles below it plus a share of its own, which starts at 0. |

`forecastSetFor()` writes the hidden checkboxes (`is_role_based`, `is_whole_role`, `include_below`) and lets the form redraw. A manager can assign targets only to people in roles below their own, and can split only a role below them. Their own target comes from the manager above.

Who may set targets for a user is decided by `get_assignable_target_user_ids()` (`forecast/utils.py`) from the **forecast target** permissions, never the opportunity ones: a superuser, a user with `forecast.view_forecasttarget`, or a user without `forecast.view_own_forecasttarget` (such as a settings admin) is unrestricted; a user holding only `view_own_forecasttarget` is limited to users in subordinate roles, never themselves.

`build_whole_role_context()` builds the split. In `below` mode each node gets `is_leaf` (no role under it) and only leaf users receive an equal share. Changing a role's figure (a manual edit) gives that role an own share, divided among its users; the button then reads **Reset Split**. `save_whole_role()` writes one `ForecastTarget` per person in the split; in `below` mode a role above others only gets targets when it was given a share of its own (`share > 0`). Deleting one of those rows calls `ForecastTarget.get_delete_notice()`, and the generic delete modal shows how the role total will add up afterwards.

### Shared period and forecast type

`ForecastTargetFormView.condition_fields` is `["assigned_to", "target_amount"]`. The period and forecast type are asked once above the rows; `process_row_data_before_create()` checks the user, the target and the shared period and forecast type for each row and copies the shared values onto it.

`ForecastTargetForm` (`Meta.exclude`) omits **`currency`** and **`current_amount`** — those values are derived from the forecast type / runtime totals rather than edited on the target form.

### Defaults, required fields and errors

- **Set Target** opens with the period and forecast type picked on the targets page (`default_period_id` / `default_forecast_type_id`, read from the `period` and `forecast_type` query params into a hidden `#forecast-defaults` holder). Each select, including those in **+ Add More** rows, is filled once when it first appears, so clearing one sticks. **+ Add More** rows are built by the view (`add_condition_row()`, called from `dispatch()`).
- Set Target For, Role, Forecast Period, Forecast Type, the user and target of each row, and the Period, Forecast Type and Role Target of a role split show a required star. Role, Period and Forecast Type are required only while on screen, so a role target saves in role mode.
- "This field is required." and the form's own field errors use the shared error box, and field errors show only after Save. Role, Period and Forecast Type have no "x" clear button (`data-allow-clear` stays `false`).

### Role-based user filtering

`ToggleRoleBasedView` filters the `assigned_to` queryset to users belonging to a selected role. Called via HTMX when the role dropdown changes; returns a replacement `<select>` widget for the user field.

### Duplicate check

`ForecastTargetFormView.check_duplicate_instance()` blocks creation of a second target with the same `(assigned_to, period, forecast_type)` triple. Caught both within the same submit (via cache) and against the database.

### Session-based condition row count

The number of open condition rows is tracked in `request.session["condition_row_count"]`. `ForecastTargetView` and `ForecastTargetFormView` read and write this key so the form can expand with the right number of rows on re-render.

### Target help text

The target amount shows a help icon with fixed text; it no longer changes with the forecast type. `UpdateTargetHelpTextView` is still routed (`update_target_help_text`) but nothing in the form calls it.

The view still has to survive a hand-made request. It answers a **POST**: `row_id` comes from the query string (default `"0"`) and the type id from `forcasts_type`, `forcasts_type_<row_id>` or `forcasts_type_0` in the form data. It looks the `ForecastType` up and picks the help text from it: "Enter the quantity" for a quantity-based type, "Enter the revenue amount" for a revenue-based one, otherwise the default text ("Enter the target amount"). Since `ab49667c3` the lookup is wrapped as

```python
try:
    forecast_type = ForecastType.objects.get(id=forecast_type_id)
    ...
except (ForecastType.DoesNotExist, ValueError, OverflowError):
    # Unknown or malformed id: keep the default help text.
    pass
```

so an id that is not a number (`forcasts_type=abc`) or too large for the database (an integer past the column's range raises `OverflowError`) keeps the default help text, the same as an id that does not exist, instead of ending in a server error (HTTP 500).

### Forecast type form

`ForecastTypeFormView` (create and edit) has no view-level permission decorator. The form view derives the permission from the URL: adding needs the add permission (or add own), editing needs the change permission (or change own on an owned record); superusers are always allowed. The form lists `name`, `is_active`, `forecast_type`, `description`; **Active** follows the name, and forecast type and description span the full width.

### Empty states (`forecast_target_view.html`)

The main template uses shared [empty-state partials](../../../templates/components/empty_state.md):

| Condition | Partial |
|-----------|---------|
| `not has_company` | `components/empty_states/activate_company.html` |
| No forecast type configured | `components/empty_state.html` with message “No Forecast Type set. Set it from settings.” (CTA button rendered outside the include when permissions allow) |

The forecast dashboard shell (`forecast_view.html`) uses the same `activate_company.html` preset when `request.active_company` is missing.

---

## Bulk creation flow

1. User opens **Set Target** (period and forecast type preselected from the page behind it). `ForecastTargetFormView` renders **Set Target For** and, for a user target, one condition row.
2. **User** — add rows with **+ Add More**. Period and forecast type are shared; each row has its own user and amount.
3. **Role** or **Role Hierarchy** — `build_whole_role_context()` lists the people (or, for the hierarchy, the roles) and the share of the total. **+ Add More** stays hidden. Submit calls `save_whole_role()`.
4. A role change still goes through `ToggleRoleBasedView`, which narrows the user list.
5. `check_duplicate_instance()` rejects a second target with the same `(assigned_to, period, forecast_type)`.

On the Forecast page, an expanded period shows a row per role (`build_period_role_rows` in `views/core/helpers.py`, template `forecast_role_row.html`). A role row opens the roles under it and the people in that role. A manager sees their own role and the roles below it, not peers or the roles above. A single role in scope gets no role rows. The table itself (Group By layout, achievement colours, trends, deals popup) is documented in [forecast_type_tab.md](forecast_type_tab.md).

### How targets show on the forecast table (v1.20.0)

- A role row's target is the **rolled-up** target of the role and the roles below it. `build_period_role_rows` also sets `row.own_target = role_targets.get((period.id, node["id"])) or 0` (the role's own users) and `row.below_target = target - row.own_target`; a role with roles below it shows the split in a help icon as `Own target: X + Team below: Y`.
- The **role split table** in Create Forecast Target (`forecast_target/whole_role_section.html`) shows **"Own target + Team below"** under a role that has roles below it, so a manager's rolled-up figure can be read the same way.
- The **Role Targets** table above the target list (`forecast_target_view.html`) is refreshed together with the list after an edit, a delete or a role total change, instead of keeping the old totals.
- The role-total warning pill on the table (`Role target <total> · now <current>`) appears when `role_row.role_target.matches` is false: the total entered for the role (`role_drift`) no longer equals the sum of its users' targets.

---

## Changes in v1.20.0 (week of 2026-12-07)

| Commit | Change |
|--------|--------|
| `263d0c53f` | Forecast table redesign: Group By cards, nested role strips, current fiscal quarter default, achievement bar colours, Currency Management amounts, trends on role rows, role figures open deals of the role and below, Best Case popup tab lists only `best_case`, Chart Analysis on the Horilla chart library, "Own target + Team below" in the role split, Role Targets table refreshed with the list, faster execution. Full description in [forecast_type_tab.md](forecast_type_tab.md) |
| `263d0c53f` | Forecast type conditions accept `exact`, `ne`, `isnull`, `isnotnull` (mapped to the calculator's `equals`, `not_equals`, `is_empty`, `is_not_empty`); before, `ne` silently matched the value |
| `ab49667c3` | `UpdateTargetHelpTextView`: malformed or oversized `forecast_type` id keeps the default help text ([Target help text](#target-help-text)) |
| `f314ab076` | `ForecastTarget` registered for the `dashboard_component` feature; the forecast app registers a target provider for Opportunity components ([dashboard_registration.md](../dashboard_registration.md#forecast-target-provider-for-target-charts-forecastdashboardpy)) |
| `01585e4c0` | `Forecast` becomes a report type, `Forecast` is tracked for historical trend reports, two default reports ([crm_report_types.md](../crm_report_types.md)) |
| `3cda0afaf` | Forecast tests moved to `horilla_crm/forecast/tests/` ([tests.md](../tests.md)) |

---

## Forecast type conditions on fields that aren't model columns

`ForecastCalculator.build_single_condition_query` (`forecast/utils.py`) asks `get_extension_condition_q(Opportunity, field, operator, value)` first; when an extension owns the field (e.g. an Opportunity custom field) the returned `Q` is used, otherwise the operator map filters the model column. Before the operator map, the shared lookup names are translated: `exact` to `equals`, `ne` to `not_equals`, `isnull` to `is_empty` and `isnotnull` to `is_not_empty` (see [forecast_type_tab.md](forecast_type_tab.md#forecast-type-conditions-forecastcalculatorbuild_single_condition_query)). The forecast type form lists extension fields through the generic condition builders ([condition_fields.md](../../horilla/contrib/generics/forms/condition_fields.md#conditionfieldprovider-extension-seam)).

---

## Related documentation

- Forecast type tab (period table, trends, charts): [forecast_type_tab.md](forecast_type_tab.md)
- Shared empty-state partials: [../../templates/components/empty_state.md](../../templates/components/empty_state.md)
- `HorillaSingleFormView` multi-instance pattern: [../../horilla/contrib/generics/views/single_form.md](../../horilla/contrib/generics/views/single_form.md)
- `HorillaListView`: [../../horilla/contrib/generics/views/list.md](../../horilla/contrib/generics/views/list.md)
