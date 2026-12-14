# Detail field helpers (`horilla_generics/views/helpers/detail_field.py`)

## Purpose

This module handles **user-specific detail view field visibility**:

- open field-selector modal,
- compute defaults for header/details sections,
- save selected field order (refusing a save with too few fields),
- reset to defaults,
- host the shared `FieldSelectorView` base and the split view and kanban card pickers (see [field_selector.md](field_selector.md)).

It integrates with:

- `HorillaDetailView` registry,
- `HorillaDetailSectionView` defaults,
- `DetailFieldVisibility` persistence model (a `UserViewPreference` subclass, see [field_selector.md](field_selector.md#models-that-store-a-selection)),
- field-level permission filtering (`filter_hidden_fields`).

---

## Core data model used

`DetailFieldVisibility` stores per-user configuration by:

- `user`
- `app_label`
- `model_name`
- `url_name`

with JSON-like fields:

- `header_fields` -> `[[verbose_name, field_name], ...]`
- `details_fields` -> `[[verbose_name, field_name], ...]`

---

## Utility functions

## `_ensure_json_serializable(fields_list)`

Normalizes all values to plain `str`, avoiding lazy translation proxy objects in JSON serialization.

## `get_detail_field_defaults_no_request(model)`

Signal-safe wrapper to compute defaults when no request is available.

## `_get_detail_field_defaults(model, request)`

Main default resolver:

1. checks if model has registered `HorillaDetailView` subclass,
2. computes effective excluded fields:
   - base excludes
   - subclass `excluded_fields`
   - auto-exclude `pipeline_field`
3. builds default header from detail view `body`,
4. builds default details from:
   - section view `get_default_body()` if `details_section_url_name` available,
   - else model field fallback.

If no registered detail view, falls back to model fields excluding `HorillaDetailView.base_excluded_fields`.

---

## View: `DetailFieldSelectorView`

```python
@method_decorator(htmx_required, name="dispatch")
class DetailFieldSelectorView(FieldSelectorView):
```

Template: `add_field_to_detail.html`

Routes (the same class serves all three):

- `generics:detail_field_selector` (open the modal, `GET`)
- `generics:save_detail_fields` (save, `POST`)
- `generics:reset_detail_fields` (`as_view(reset_only=True)`, `POST`)

Class settings: `requires_url_name = True`, `modal_title = "Detail Fields"`, `form_selector = "#detailFieldSelectorForm"`, `min_header_fields = 3`, `min_details_fields = 5`. `_saved_response()` and `_reset_response()` both return `ScriptResponse(extra="closeContentModal();", reload=True)`.

### Request expectations (`GET`)

Required params:

- `app_label`
- `model_name`
- `url_name`

Optional params:

- `details_section_url` (explicit detail-section URL name override)
- `pk` (passed by caller; not directly required for selector logic)

### Processing flow

1. validate params and resolve model via `apps.get_model`.
2. compute base excludes for selector.
3. inspect registered detail view class for:
   - `excluded_fields`
   - `pipeline_field` (auto-excluded)
   - `details_section_url_name` and section-view excludes/default body
   - optional `get_available_fields_for_selector(request, model)` hook (advanced override)
4. build full candidate model field list.
5. filter candidates by `filter_hidden_fields` (user permissions).
6. get defaults from `_get_detail_field_defaults(...)`.
7. load existing `DetailFieldVisibility` record (if any).
8. choose effective current values:
   - saved fields if present
   - otherwise defaults
9. resolve verbose names in current request language.
10. remove excluded and hidden fields again for safety.
11. compute available lists:
   - `header_available`
   - `details_available`
12. detect `has_custom_visibility` by comparing saved names vs default names.
13. render modal template with all lists + hidden inputs.

### Response behavior on invalid input

Returns inline HTML error snippets (status 200) for missing/invalid model parameters, so modal UX can still render message.

---

## Saving (`DetailFieldSelectorView.form_valid`)

`SaveDetailFieldsView` no longer exists: the shared view saves and resets, and the URL name `save_detail_fields` points at `DetailFieldSelectorView`. `post()` (inherited from `FieldSelectorView`) resolves the model (`400` if unknown), reads `url_name` (`400` if missing) and calls `form_valid`.

### Expected POST

- `app_label`
- `model_name`
- `url_name`
- repeated `header_fields` values (ordered)
- repeated `details_fields` values (ordered)

### Flow

1. normalise `model_name` (`_scope_names`: strip quotes and a dotted `app.` prefix).
2. **Minimum check.** If the header has fewer than `min_header_fields` or the details fewer than `min_details_fields`, the context is rebuilt and, per section, `required = min(minimum, fields the section offers)`. A section below its requirement is reported (`"Header needs at least 3 fields."`, `"Details needs at least 5 fields."`, joined in one message) and **nothing is saved**: `_empty_selection_response` redraws the open modal with each section as submitted (an emptied section stays empty, `_show_empty`) and the message in the error box above Save, targeting `#detailFieldSelectorForm`. Before this check, emptying only the header or only the details saved an empty list, which the dialog read as "nothing saved" and showed the full defaults.
3. filter the submitted names through `filter_hidden_fields`.
4. map names to verbose labels.
5. compute defaults via `_get_detail_field_defaults(...)`.
6. `get_or_create` the `DetailFieldVisibility` row with those defaults.
7. store the submitted lists after `_ensure_json_serializable` and save.
8. return `_saved_response()`.

---

## Reset

`ResetDetailFieldsView` no longer exists. `reset_detail_fields` is `DetailFieldSelectorView.as_view(reset_only=True)`.

Expected POST: `app_label`, `model_name`, `url_name`. `_reset_selection` deletes the user's `DetailFieldVisibility` rows for that model and `url_name` and returns the same close-and-reload `ScriptResponse`. Effect: the next selector open or render uses computed defaults.

---

## View: `SplitColumnSelectorView`

```python
class SplitColumnSelectorView(FieldSelectorView):
    visibility_model = SplitViewFieldVisibility
    fields_attr = "details_fields"
    selector_url_name = "generics:split_column_selector"
    modal_title = _("Split View Fields")
    min_visible = 5
```

Template `field_selector_modal.html` · Route `generics:split_column_selector` · HTMX-only.

Per-user selection and order of the fields shown in the **split view's detail panel**. It now has its own table, `SplitViewFieldVisibility` (one row per user, app label and model), instead of borrowing `DetailFieldVisibility` rows with `url_name="split_view"`; `HorillaDetailView.get_split_field_visibility()` reads the new table.

- `GET` (`app_label`, `model_name`): lists selectable model fields (editable, minus base/`excluded_fields`/`split_excluded_fields`/`pipeline_field` of the registered detail view, minus fields hidden by `filter_hidden_fields`, plus custom-field definitions when `field_management` is installed). Shows the saved list, or all fields when nothing is saved. Bad model returns an inline error.
- `POST`: saves the posted `visible_fields` (order kept, unknown names dropped) and returns `ScriptResponse(extra="closeModal();", reload=True)`. A save with fewer than 5 fields (or fewer than the model offers, if smaller) is refused with "Select at least 5 fields to display." With `reset` it deletes the row and closes/reloads. Bad model returns `400`.

---

## View: `KanbanCardFieldSelectorView`

Picks the fields shown on kanban cards; stored in `KanbanPreference.card_fields` under the kanban view class name. Full description in [field_selector.md](field_selector.md#kanbancardfieldselectorview).

---

## Integration with detail page

`HorillaDetailView.get_context_data` builds:

```text
change_fields_url = /generics/detail-field-selector/?app_label=...&model_name=...&url_name=...&pk=...
```

and optionally appends `details_section_url` inferred from tab config.

This URL opens selector modal and controls both:

- top header field set
- details section field set

for the specific detail URL context (`url_name` scoped visibility).

---

## Template workflow (`add_field_to_detail.html`)

The selector modal:

- posts to `save_detail_fields`,
- shows a refusal message in the shared error box (`{% error_box error extra_attr="data-field-error" %}`) above the buttons; the footer no longer has a top border,
- keeps hidden ordered inputs for selected header/details fields,
- supports moving fields between available/visible columns and reordering by drag and drop (SortableJS, `initDetailSelectorSortable()` in `static/assets/js/global.js`; initialised again after htmx swaps). Items are plain rows with a grip icon, not links with arrow and move up/down buttons; the hidden inputs and the placeholder row are kept in sync as items move,
- has reset button posting to `reset_detail_fields`.

Response scripts close modal and trigger page content reload.

---

## Example 1: open selector from detail view

Detail context provides:

```text
.../generics/detail-field-selector/?app_label=leads&model_name=lead&url_name=leads_detail&pk=42
```

HTMX button pattern:

```html
<button
  hx-get="{{ change_fields_url }}"
  hx-target="#contentModalBox"
  hx-swap="innerHTML"
  onclick="openContentModal()">
  Change Fields
</button>
```

---

## Example 2: save selected field order

Selector form submits:

```text
app_label=leads
model_name=lead
url_name=leads_detail
header_fields=title
header_fields=lead_owner
details_fields=first_name
details_fields=last_name
details_fields=email
```

Server stores ordered pairs in `DetailFieldVisibility` for current user and reloads detail content.

If only two `header_fields` were posted, the response instead redraws the modal with "Header needs at least 3 fields." and saves nothing.

---

## Example 3: reset to defaults

POST:

```text
app_label=leads
model_name=lead
url_name=leads_detail
```

Result:

- custom row deleted,
- detail fields revert to computed defaults from detail/section view settings and model excludes.

---

## Advanced customization hook

A detail view class can implement:

```python
@classmethod
def get_available_fields_for_selector(request, model):
    return default_header, default_details, allowed_field_names
```

If provided, selector respects `allowed_field_names` to constrain what users can choose.

---

## Notes

- `pipeline_field` is auto-excluded from both header and details selector to prevent duplication with pipeline UI.
- Visibility is scoped by `url_name`, so the same model can have different field layouts on different detail routes.
- Hidden field permissions are enforced in both selector population and save stage.
- The minimums (`min_header_fields`, `min_details_fields`) are class settings of `DetailFieldSelectorView`.

---

## Summary

`detail_field.py` is the field-layout customization layer for detail pages: it computes smart defaults from detail view classes, persists per-user field order by URL context, and exposes HTMX endpoints to save/reset layouts safely under permission constraints.

---

## Changes in v1.20.0 (week of 2026-12-07)

- `DetailFieldSelectorView` is now a `FieldSelectorView` and also serves the save and reset routes; `SaveDetailFieldsView` and `ResetDetailFieldsView` were removed (URL names unchanged).
- A save with a header under 3 fields or details under 5 fields is refused and nothing is saved; the modal is redrawn with the message.
- `SplitColumnSelectorView` stores into the new `SplitViewFieldVisibility` table and needs at least 5 fields.
- `KanbanCardFieldSelectorView` added (kanban card fields, up to 5 body fields).
- `DetailFieldVisibility` now inherits `UserViewPreference` (`related_name="%(class)s_set"`, `CASCADE`).
- See [field_selector.md](field_selector.md) for the shared contract.
