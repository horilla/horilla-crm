# List column helpers (`horilla_generics/views/helpers/list_column.py`)

## Purpose

This module manages **per-user list column visibility and ordering**.

It provides:

1. utility to resolve default columns from the view class by URL name,
2. modal view to select visible columns (a `FieldSelectorView`, see [field_selector.md](field_selector.md)),
3. the save of the column selection (the same view, on POST),
4. the reset to defaults (the same view mounted with `reset_only=True`).

Persistence is handled with `ListColumnVisibility` scoped by user/model/context/url.

---

## Data model and scope

`ListColumnVisibility` entries are keyed by:

- `user`
- `app_label`
- `model_name`
- `context` (derived from referrer path)
- `url_name`

Stored fields used here:

- `visible_fields` (ordered `[[verbose, field], ...]`)
- `removed_custom_fields` (preserves removed non-model/custom fields)

This allows the same model to have different visible columns on different pages/routes.

---

## Utility: `get_default_columns_from_view(...)`

```python
get_default_columns_from_view(url_name, app_label, model_name, request)
```

### What it does

1. resolves URL pattern by `url_name` (supports `app:name` and bare names),
2. extracts view class from callback,
3. verifies it is a `HorillaListView` subclass,
4. reads class `columns`,
5. returns ordered field names (tuple/list second item or raw string entries).

Returns `None` when URL/view cannot be resolved.

### Why used

Related helpers: `get_view_columns(url_name, app_label, model_name)` returns the
view's full `[[label, field], ...]` list (labels resolved to the model field's
`verbose_name`, in English, so the stored label stays the translation key), and
`get_view_exclude_columns(url_name)` returns the view's `exclude_columns`. Both
use `_resolve_list_view_class(url_name)`.

Used to compare current selected columns against view defaults so UI can detect `has_custom_visibility` (including custom order changes).

---

## View: `ListColumnSelectFormView`

```python
@method_decorator(htmx_required, name="dispatch")
class ListColumnSelectFormView(FieldSelectorView):
```

- HTMX-only (`@htmx_required`)
- template: `field_selector_modal.html` (shared with the split view and kanban card pickers; the old `add_column_to_list.html` was removed)
- `modal_title = "List Fields"`, `selector_url_name = "generics:column_selector"`, `min_visible = 1` (inherited)
- routes: `generics:column_selector` (open and save) and `generics:reset_columns_to_default` (`as_view(reset_only=True)`)

It is no longer a `FormView` and no longer uses `ColumnSelectionForm`. The model lookup, the scope, the save/reset routing and the refusal of an empty save come from `FieldSelectorView`; this class keeps the list-specific parts: `ListColumnVisibility` storage keyed by `path_context` and `url_name`, the removed custom columns, the session key and the cache key. The names `get_context_data` and `form_valid` are kept because the Field Management custom fields extension wraps them.

Overridden hooks:

| Hook | Behaviour |
|------|-----------|
| `_load_scope` | also reads `path_context` from the referrer |
| `_saved_row` | the user's `ListColumnVisibility` for model, `context` and `url_name` |
| `_scope_model_name` | model name as posted (rows are keyed by it) |
| `_build_all_fields` | one helper that returns `(all_fields, model_fields, view_exclude_columns)`; it used to be repeated in `get_context_data` and `form_valid` |
| `_clean_selection` | labels the posted names but, unlike the other pickers, keeps names that are not model fields (view columns, `cf_*` custom columns) |
| `_save_selection` | stores the columns, tracks `removed_custom_fields`, updates the session key and clears the cache key |
| `_reset_selection` | deletes the row, the session key and the cache key |
| `_saved_response` | `ScriptResponse(reload=True, close=True)` |

The picker context is converted to the generic `(label, name, icon, slot)` rows and supplies its own `selector_url`, `form_target="#fieldSelectorForm"`, `form_swap="outerHTML"`, `model_name_value` (`app_label.model_name`), `reset_url` (`generics:reset_columns_to_default`) and `reset_vals`.

### Minimum

A save with no columns is refused (`min_visible = 1`): the modal is redrawn with the fields as submitted, the `exclude` setting is kept, and "Select at least one field to display." appears above Save. Previously an empty list was saved and the next list load failed with a 500, because the row template reads the first column. As a second guard, `list_view_rows.html` and `card_view_cards.html` now render rows only `{% if columns %}`, so a list with no visible fields shows no rows instead of failing.

### Permission check (`dispatch`)

For `url_name=related_list_content`, a non-superuser needs `<app>.view_<model>`
for the posted/queried model; otherwise an error message is shown and
`ScriptResponse(msgs=True, reload=True, close=True)` is returned.

### Scope

Reads:

- `app_label`
- `model_name` (normalizes dotted names)
- `url_name`
- referrer-derived `path_context`
- current user

(Handled by `_load_scope` and `get_context_data` now; there is no form class.)

### `get_context_data` (main selector builder)

Builds two lists:

- `visible_fields`
- `available_fields`

Flow highlights:

1. resolve model, collect model fields (`instance.columns` if present, else model fields), leaving out `GenericForeignKey` component fields (`content_type`/`object_id`) and the view's `exclude_columns`.
1b. when `url_name` resolves to a list view with `columns`, the view's columns come first and the remaining model fields follow as available fields (model fields whose name or label duplicates a view column, e.g. `status_col` vs Status, are dropped).
2. map choice fields to `get_<name>_display`.
3. filter hidden fields via `filter_hidden_fields`.
4. load `ListColumnVisibility` row for user/model/context/url.
5. filter stored `visible_fields` and `removed_custom_fields` by current permissions.
6. store current visible field names in session key:
   - `visible_fields_<app>_<model>_<context>_<url_name>`
7. prevent duplicate appearance by treating raw and display variants (`field` + `get_field_display`) as equivalent.
8. handle related-field parent hiding for `__` paths.
9. apply explicit `exclude` query param and sensitive-field exclusions (`id`, `additional_info`) for available list.
10. compute `has_custom_visibility` by comparing current set/order against view defaults from `get_default_columns_from_view`.

Context also includes `app_label`, `model_name`, `url_name`, `exclude_fields`, and any `form_error`.

---

## Saving: `form_valid` / `_save_selection`

Triggered by POST to `column_selector`; `FieldSelectorView.form_valid` calls `_clean_selection`, the minimum check, then `_save_selection`.

### Input

- `app_label`
- `model_name`
- `url_name`
- repeated `visible_fields` (ordered)

### Processing

1. validate model identifiers.
2. normalize `model_name`.
3. filter submitted field names through `filter_hidden_fields`.
4. rebuild all/verbose maps from model columns.
5. include prior custom fields from existing visibility row.
6. build final ordered `visible_fields` payload as `[[verbose, field], ...]`.
7. maintain `removed_custom_fields`:
   - add removed non-model custom fields,
   - remove entries that user added back.
8. update session key with plain visible field names.
9. delete old visibility row and create new one (same key scope).
10. clear cache key:
   - `visible_columns_<user>_<app>_<model>_<context>_<url_name>`
11. return `ScriptResponse(reload=True, close=True)`.

### Error responses

- missing app/model -> JSON error payload
- invalid model -> JSON error payload

---

## Reset

`ResetColumnToDefaultView` was removed. The route `generics:reset_columns_to_default` is `ListColumnSelectFormView.as_view(reset_only=True)`.

- HTMX-only
- method: `POST`

### Behavior

1. validates `app_label` + `model_name` (+ optional `url_name`).
2. computes same `path_context` from referrer.
3. deletes matching `ListColumnVisibility` row.
4. removes matching session key.
5. clears cache key.
6. returns `ScriptResponse(reload=True, close=True)`.

An unknown model returns `400`; a missing `url_name` is not required for the list picker (it is for the detail picker).

---

## Context path scoping (`path_context`)

`path_context` is derived from `HTTP_REFERER` path:

- strips leading/trailing `/`
- replaces `/` with `_`
- removes trailing numeric suffix (`_\d+`)

This prevents collisions where the same model appears in different screens (or object-specific URLs).

---

## Interaction with list rendering

`HorillaListView`/mixins read visibility data from:

- `ListColumnVisibility`,
- session/cache keys created by this helper.

So after save/reset, triggering `#reloadButton` causes list view to re-render using updated column visibility/order.

The selector modal (`field_selector_modal.html`, shared by the list, split view and kanban card pickers) renders each item as a plain row with a grip icon. Items are dragged between the Available and Visible lists and reordered in the Visible list with SortableJS (`initColumnSelectorSortable()` in `static/assets/js/global.js`, initialised again after htmx swaps); the hidden select that is posted is kept in sync. There are no add, remove, or move up/down buttons.

---

## Example 1: Open column selector modal

```html
<button
  hx-get="{% url 'horilla_generics:column_selector' %}?app_label=leads&model_name=Lead&url_name=leads_list"
  hx-target="#modalBox"
  hx-swap="innerHTML"
  onclick="openModal()">
  List Fields
</button>
```

---

## Example 2: Save selected visible columns

POST payload shape (core `User` list example):

```text
app_label=core
model_name=User
url_name=user_list_view
visible_fields=get_avatar_with_name
visible_fields=email
visible_fields=role
visible_fields=get_role_display
```

For choice fields, the column picker may store the raw field name (e.g. `role`) while `all_fields` uses `get_<field>_display`; both are treated as visible so the field does not appear in both panels.

Result:

- new `ListColumnVisibility` row persisted for current context,
- list reloads with this order.

---

## Example 3: Reset to view defaults

POST:

```text
app_label=leads
model_name=Lead
url_name=leads_list
```

Result:

- custom visibility row deleted,
- session/cache invalidated,
- list reloads with default columns from view class (or fallback model columns).

---

## Example 4: Exclude specific fields from selector

Caller can pass:

```text
.../column-selector/?app_label=leads&model_name=Lead&url_name=leads_list&exclude=message_id,is_convert
```

Those fields remain unavailable even if visible by permissions.

---

## Notes

- Hidden field permissions are enforced in both visible and available panels.
- Choice display methods are handled specially to avoid duplicates (`field` vs `get_field_display`).
- Custom/non-model columns are preserved through `removed_custom_fields` so users can remove/re-add them without losing labels.

---

## Summary

`list_column.py` is the column-visibility control layer for list UIs: it computes defaults from real view classes, tracks per-user context-specific selections, and safely persists/resets column order while respecting field permissions and cache/session consistency.

---

## Changes in v1.20.0 (week of 2026-12-07)

- `ListColumnSelectFormView` is a `FieldSelectorView` (not a `FormView`) on the shared `field_selector_modal.html`; `add_column_to_list.html` and `ResetColumnToDefaultView` were removed (the reset URL now mounts the same view with `reset_only=True`).
- The gear menu action is named **List Fields** (was "Add Column to List").
- Saving with no columns is refused; list and card rows render only when there are columns.
- `ListColumnVisibility` inherits `UserViewPreference` (`related_name="%(class)s_set"`, `on_delete=CASCADE`).
- Kanban boards no longer read `ListColumnVisibility`: `HorillaKanbanView.list_column_visibility = False`, they use the view's own `columns` or the user's saved card fields.
