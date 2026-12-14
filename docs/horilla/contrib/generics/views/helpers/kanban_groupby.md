# Kanban & GroupBy helpers (`horilla_generics/views/helpers/kanban_groupby.py`)

## Purpose

This helper module provides these HTMX endpoints:

1. **settings modal** for choosing the group-by field(s) (`HorillaKanbanGroupByView`),
2. **Kanban load-more** proxy (`KanbanLoadMoreView`),
3. **GroupBy load-more** proxy (`GroupByLoadMoreView`),
3b. **GroupBy expand** proxy (`GroupByExpandView`),
4. **Group By preference save** (`GroupByPreferenceSaveView`, new).

It connects navbar actions and templates to the actual `HorillaKanbanView` / `HorillaGroupByView` subclass instances registered per model.

The per-user card fields of the kanban board are picked in a different modal, `KanbanCardFieldSelectorView` (see [field_selector.md](field_selector.md)).

---

## 1) `HorillaKanbanGroupByView`

```python
@method_decorator(htmx_required, name="dispatch")
class HorillaKanbanGroupByView(FormView):
```

- HTMX-only (`@htmx_required`)
- template: `kanban_settings_form.html`
- form: `KanbanGroupByForm` for the kanban, `GroupByForm` when `view_type=group_by` (chosen by `get_form_class()`)
- route: `horilla_generics:create_kanban_group`
- navbar action name: **Kanban Group By** (was "Kanban Settings"). The "Group By Settings" action was removed from the Group By layout: that page now saves its own choice (see [GroupByPreferenceSaveView](#4-groupbypreferencesaveview)). The `view_type=group_by` branch of this view is still reachable by URL and by the Field Management custom group-by extension.

### What it configures

Per-user group-by preference for a model, in one of two tables (the `view_type` column is gone):

- `view_type=kanban` (default) -> `KanbanPreference.field_name`, a single field (the board's columns)
- `view_type=group_by` -> `GroupByPreference.field_name`, an ordered comma separated list (the grouped table's nesting)

`view_type` is now only a hidden request/form value (`KanbanGroupByForm.view_type`, a non-model `CharField`); it is not stored.

### `get_form_kwargs` behavior

Reads request params:

- `model`
- `app_label`
- `view_type`
- optional `exclude_fields` CSV
- optional `include_fields` CSV

Builds form `instance=<form model>(...)` (`KanbanPreference` or `GroupByPreference`) so save targets current user+model.

On a GET (not a re-render after a submit) the form's `field_name` initial is the field the board is using now, from `_get_current_group_field`:

1. the user's saved value from the matching table (`GroupByPreference` for `group_by`, else `KanbanPreference`); for Group By the whole comma list is split into several initial values, and the saved value is used when its first name is still allowed,
2. else the registered view's default `group_by_field` (kanban or group-by registry by `view_type`),
3. else the first allowed field.

A saved or default field that is no longer allowed (hidden or excluded for the user) is skipped. After a failed submit the posted value is kept. The field is labelled "Field Name" for the kanban and "Group By" for the multi-select, and is required. Fields with `editable=False` are not offered (`GroupByFieldsMixin.get_model_groupby_fields` skips them).

A `KanbanPreference` row created by the card field picker has `field_name=""`; it counts as "no saved group", so the view default applies.

### Forms (`forms/generics.py`)

- `KanbanGroupByForm(ModelForm)`: model `KanbanPreference`, fields `model_name`, `field_name`, `app_label` (the hidden `view_type` is a declared non-model field). The form builds its choices from `self._meta.model(...)`, so a subclass with another model gets that model's `get_model_groupby_fields`.
- `GroupByForm(KanbanGroupByForm)`: model `GroupByPreference`; `field_name` is a `MultipleChoiceField(required=True, label="Group By")`. `clean_field_name` joins the picked names with commas **in the order the user picked them**: the template posts a hidden `field_order` (comma separated) because a select's own value order follows the option order; names in `field_order` come first, any remaining selected names follow, duplicates dropped.

### Template (`kanban_settings_form.html`)

The heading comes from `settings_title`. A required field gets a red asterisk. When the field widget has `allow_multiple_selected` (the Group By form) the template renders a `<select multiple class="js-example-basic-single">` with the saved values selected and a hidden `#groupFieldOrder` input; an inline script keeps `order` in pick order (first picked = main group) and re-appends the chosen options in that order so the Select2 chips show it. Otherwise it renders the single select as before.

### `get_context_data`

Adds:

- `group_by_view_type`
- `settings_title`:
  - `"Group By Settings"` when `view_type=group_by`
  - `"Kanban Group By"` otherwise

### `form_valid`

1. sets `form.instance.user` server-side
2. saves the preference (`GroupByFieldsMixin.save()` validates every name, deletes the user's existing row for the model, saves the new one; `KanbanPreference.save()` first copies the previous `card_fields` when the new instance has none, so changing the group field never drops the user's card fields)
3. returns:
   - kanban -> `ScriptResponse(close=True, reload=True)`
   - group_by -> a script that closes the modal, deletes any old `?group_by=` from the address bar (`history.replaceState`) and either sets `#groupByValue` to the saved list and triggers `change`, or clicks `#reloadButton` when that input is absent.

---

## 2) `KanbanLoadMoreView`

```python
class KanbanLoadMoreView(LoginRequiredMixin, View):
```

- HTMX-only
- route: `horilla_generics:kanban_load_more`
- URL pattern: `kanban-load-more/<app_label>/<model_name>/`

### Flow

1. resolves model with `apps.get_model(app_label, model_name)`.
2. gets model-specific kanban view class from `HorillaKanbanView._view_registry`.
3. instantiates that view class, injects:
   - `request`
   - `model`
   - `kwargs`
4. delegates to `view.load_more_items(request)`.

If class not registered or errors occur, returns reload script with flash message.

---

## 3) `GroupByLoadMoreView`

```python
class GroupByLoadMoreView(LoginRequiredMixin, View):
```

- route: `horilla_generics:group_by_load_more`
- URL pattern: `group-by-load-more/<app_label>/<model_name>/`

Same pattern as kanban loader, but uses:

- `HorillaGroupByView._view_registry`
- `view.load_more_items(request)` from groupby view.

---

## 3b) `GroupByExpandView`

```python
class GroupByExpandView(LoginRequiredMixin, View):
```

- HTMX-only, GET
- route: `generics:group_by_expand`
- URL pattern: `group-by-expand/<app_label>/<model_name>/`

Lazily expands one group-by node: needs `view_<model>` permission, looks up the
subclass in `HorillaGroupByView._view_registry` and delegates to
`view.expand_group(request)`, which returns that group's immediate children
(sub-groups, or its first page of rows). Failures reload with a flash message.

---

## 4) `GroupByPreferenceSaveView`

```python
class GroupByPreferenceSaveView(LoginRequiredMixin, View):
```

- route: `generics:group_by_preference_save`
- URL pattern: `group-by-preference/<str:app_label>/<str:model_name>/`
- method: `POST` only (not marked `htmx_required`; the page posts with `fetch`)

The Group By page forgot the fields a user picked with its own selectors (they only lived in the address bar). Now each change is saved. `post()`:

1. resolves the model (`app_label` may be dotted; `LookupError` -> `404`),
2. requires `<app>.view_<model>` (else `403`),
3. reads the POST value `fields` (comma separated), strips, drops blanks and duplicates, keeping order; no names -> `400`,
4. saves `GroupByPreference(model_name=model.__name__, app_label=..., user=request.user, field_name=",".join(names))`; a `ValidationError` (a name that is not a valid, visible group field) -> `400`,
5. returns `204`.

`group_by_builder.js` (data attributes `data-group-by-param`, `data-save-url`, `data-csrf-token` on its `<script>` tag) posts `fields=<comma list>` with `fetch` (`X-CSRFToken` from the page or the `csrftoken` cookie) whenever the user changes the selectors, then triggers `change` on `#groupByValue`. A failed save only logs to the console. The script no longer mirrors the choice into the page URL. `HorillaGroupByView` reads the saved list when the URL has no `group_by` (see [groupby.md](../groupby.md)).

Example:

```text
POST /generics/group-by-preference/leads/Lead/
fields=lead_status,lead_source,industry
```

Saved as one `GroupByPreference` row with `field_name="lead_status,lead_source,industry"`.

---

## Grouping by a field that isn't a model column

`GroupByFieldsMixin.get_model_groupby_fields()` lists only model fields and `save()` validates the names against them, so a field that isn't a model column can't go through the settings form. An `_inherit_view` extension on `HorillaKanbanGroupByView` (`field_management/extensions/custom_fields_group_by.py`) adds the choice in `get_form` and stores it directly in `post`: it deletes the user's existing row and `bulk_create`s the new one in the right table (`GroupByPreference` for `view_type=group_by`, else `KanbanPreference`, where it also carries over the saved `card_fields` so choosing a custom group field keeps the card selection). The views that read the preference then resolve it through `get_group_field` — see [list.md](../list.md#extension-hooks-for-fields-that-arent-model-columns).

---

## Why proxy helper views exist

Kanban/GroupBy subclasses live in app modules (`leads`, `contacts`, etc.), but load-more routes are centralized under the `generics` app.

These helper views act as dynamic dispatchers:

- identify model from URL,
- find proper registered subclass,
- call subclass logic with current request filters/search params.

This avoids duplicating load-more URLs for every app.

---

## Integration points

### Navbar actions

`horilla_generics/views/navbar.py` builds settings actions like:

- `...create_kanban_group?...&view_type=kanban`
- `...create_kanban_group?...&view_type=group_by` (no gear menu entry any more)

### Settings template

`kanban_settings_form.html` posts to `create_kanban_group` and shows a `field_name` dropdown from form choices.

### Load-more templates

- kanban cards: `partials/kanban_items.html`
  - calls `kanban_load_more` with `column_key`, `page`, and current query params
- group-by rows: `partials/list_view_rows.html` / `partials/group_by_load_more_rows.html`
  - calls `group_by_load_more` with `group_key`, `page`.

---

## Example 1: open Kanban settings modal

```html
<button
  hx-get="{% url 'horilla_generics:create_kanban_group' %}?model=Lead&app_label=leads&exclude_fields=lead_owner&view_type=kanban"
  hx-target="#modalBox"
  hx-swap="innerHTML"
  onclick="openModal()">
  Kanban Group By
</button>
```

On save, modal closes and triggers `#kanbanBtn` click to refresh board with new group field.

---

## Example 2: open GroupBy settings modal

```html
<button
  hx-get="{% url 'horilla_generics:create_kanban_group' %}?model=Lead&app_label=leads&exclude_fields=lead_owner&view_type=group_by"
  hx-target="#modalBox"
  hx-swap="innerHTML"
  onclick="openModal()">
  Group By Settings
</button>
```

On save, triggers `#groupByBtn` refresh.

---

## Example 3: Kanban load more request

From card template:

```text
/generics/kanban-load-more/leads/Lead/?column_key=3&page=2&search=abc&view_type=all
```

Helper resolves `Lead` -> `LeadKanbanView` via registry and returns next card fragment.

---

## Example 4: GroupBy load more request

```text
/generics/group-by-load-more/leads/Lead/?group_key=5&page=3&search=abc
```

Helper resolves `Lead` -> `LeadGroupByView` and returns additional table rows.

---

## Error behavior

- model lookup failure / missing view class / runtime error:
  - flashes `messages.error(...)`
  - returns script response that triggers reload button.

This keeps the UI from staying in a broken partial state.

---

## Summary

`kanban_groupby.py` is the dispatch-and-settings bridge between generic routes and model-specific kanban/group-by views. It centralizes group-by preference saving and incremental load-more plumbing while preserving each app’s subclass behavior through registry-based delegation.

---

## Changes in v1.20.0 (week of 2026-12-07)

- `KanbanGroupBy` became `KanbanPreference` (no `view_type`, new `card_fields`); Group By got its own `GroupByPreference` table with several ordered fields.
- New `GroupByForm` (ordered multi-select) and `GroupByPreferenceSaveView` (`group-by-preference/`).
- Navbar: "Kanban Settings" is now **Kanban Group By**; "Group By Settings" was removed from the Group By layout; a **Kanban Card Fields** action was added next to Kanban Group By.
- `custom_fields_group_by` stores into the correct table and keeps card fields.
