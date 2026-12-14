# Table extras for dashboard components (`dashboard/table_extras.py`)

A table component lists model fields. Some models have more worth showing or doing: a review job's `record` is a method, a pending review has a Review button, and an approval belongs to a user through more than a field. A module registers those once and **every** table component of that model offers the columns, shows the buttons and reads the right records. Source: [table_extras.py](../../../../horilla/contrib/dashboard/table_extras.py). Overview: [dashboard.md](dashboard.md).

## API

```python
register_table_extras(model, columns=None, actions=None, own_records=None)
get_extra_columns(model)      # [(name, label), ...]
get_row_actions(model)        # list of row actions (calls actions() if it is a function)
has_own_records(model)        # bool
get_component_queryset(user, model, viewable=False)
```

| Argument | Meaning |
|----------|---------|
| `columns` | list of `(name, label)`: attributes or methods of the model that can be picked as table columns. They are added by `get_column_choices` (after the fields, skipping taken names), and `get_table_data` labels them from the registration |
| `actions` | row actions as a list view declares them (`action`, `src`, `attrs` ...), **or a function returning them**, for actions that can only be imported once apps are loaded |
| `own_records` | `function(user, queryset)` returning the records of `queryset` that belong to `user` |

The registry is a module-level dict `_EXTRAS` keyed by model class. Calling `register_table_extras` again for a model replaces its entry.

## `own_records`

A model with `own_records`:

- is offered in the module list of the component form to every user (`has_own_records` in `DashboardCreateForm.__init__`), whatever the view permission;
- has its components (KPI, chart, table) read only those records: `get_component_queryset(user, model)` returns `own_records(user, model.objects.all())`; otherwise it returns `get_queryset_for_module(user, model)`, or `get_viewable_queryset(user, model)` when `viewable=True` (tables use the list view's rule with subordinates and shared records).

The chart view, `get_kpi_data`, the report-less chart data and `get_table_data` all go through `get_component_queryset`. A model must also have the `dashboard_component` feature to be selectable as a module at all (`register_model_for_feature(app_label=..., model_name=..., features=["dashboard_component"])`).

## Row actions

`get_table_data` sets `visible_actions` to `get_row_actions(model)`, so a table component of the model shows the same buttons as the list.

## Registered today

| Model | Registered in | Columns | Actions | `own_records` |
|-------|---------------|---------|---------|---------------|
| `ApprovalInstance` | `horilla/contrib/process/approvals/dashboard.py` | `("content_object", "Record")` | `ApprovalJobListView.actions` (Respond) | `pending_approvals_of(user, queryset)`: pending, active approvals where the user is an approver of an open step (named user, role, record owner or delegate), even for an admin who may view every approval |
| `ReviewJob` | `horilla/contrib/process/reviews/dashboard.py` | `("record", "Record")` | `ReviewJobListView.actions` (Review) | none |

`approvals/registration.py` also registers `ApprovalInstance` for the `dashboard_component` feature. `pending_approvals_of` is shared with the home Pending Approvals table (`create_pending_approvals_table`), which uses `generator.build_table_from_queryset`.

## Example

```python
from horilla.contrib.dashboard.table_extras import register_table_extras

def _row_actions():
    from .views import TicketListView   # imported late: needs the apps loaded
    return TicketListView.actions

def my_tickets(user, queryset):
    return queryset.filter(assignee=user)

register_table_extras(
    Ticket,
    columns=[("age_in_days", _("Age"))],
    actions=_row_actions,
    own_records=my_tickets,
)
```

Put it in the app's `dashboard.py` (listed in `auto_import_modules`).
