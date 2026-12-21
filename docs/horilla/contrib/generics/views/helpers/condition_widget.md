# Condition widget helpers (`horilla_generics/views/helpers/condition_widget.py`)

## Purpose

This module provides HTMX helper endpoints for condition/filter builders:

1. removing a condition row,
2. rendering the correct **value input widget** based on selected field type,
3. updating operator dropdown options by field type (OOB swap),
4. returning model field choices for dynamic field selectors.

It is used by generic single-form condition rows, automation/rule UIs, dashboard condition builders, and forecast condition sections.

---

## Views in this module

## 1) `RemoveConditionRowView`

```python
class RemoveConditionRowView(LoginRequiredMixin, View):
```

- HTMX-only (`@htmx_required`)
- method: `DELETE`
- endpoint: `horilla_generics:remove_condition_row`
- behavior: returns empty `HttpResponse("")` (200), so front-end can remove the row element.

Typical template usage:

```html
<button hx-delete="/generics/remove-condition-row/{{ row_id }}/" ...>
```

---

## 2) `GetFieldValueWidgetView`

```python
class GetFieldValueWidgetView(LoginRequiredMixin, View):
```

Main endpoint for dynamic value-input rendering after field/operator changes.

### Input parameters

Common GET params:

- `row_id`
- `field_<row_id>` or `field`
- `operator_<row_id>` (or fallback)
- `value_<row_id>` / `value_start_<row_id>` / `value_end_<row_id>`
- `model_name` (or inferred via content type `model`)
- `condition_model` (used to decide whether to emit operator OOB swap)

### No field chosen yet

When the module has just changed there is no field. `get` then returns the generic operator list (`field_type = "other"`, no model field) instead of an empty string, as long as a target model can be resolved; the value widget is a plain text input. Previously a missing `field_name` returned `""`.

### Model resolution behavior

If `model_name` is missing, it tries:

- `model` query param as content type id (`HorillaContentType`)
- resolves `ct.model`

### Output behavior

1. Builds value widget HTML via `_get_value_widget_html(...)`.
2. For single-form condition rows, optionally builds out-of-band operator select HTML via `_get_operator_oob_html(...)`.
3. Concatenates both and renders through Django template engine (`Template("{{ widget_html }}")`) before returning response.

---

## Operator OOB update (`_get_operator_oob_html`)

When `condition_model` and `row_id` are present, this method:

1. resolves model + selected field,
2. if `field_name` is a real Django field on the model, maps it to a normalized field type (`_get_field_type_for_condition`); otherwise falls back to the **condition-field extension registry** (`get_condition_field_widget_info(field_name)`, from [`condition_fields.py`](../../forms/condition_fields.md#condition-field-extension-registry)) and uses its `operator_type` — no operator dropdown is emitted if neither resolves the field,
3. pulls operator choices from `OPERATOR_CHOICES`,
4. returns an OOB wrapper:
   - container id: `id_operator_<row_id>_container`
   - `hx-swap-oob="true"`
   - `<select name="operator_<row_id>">...`
5. wires select change to call `get_field_value_widget` again with proper `hx-include`.

This keeps operator/value widgets in sync (e.g., changing to `between` swaps to two inputs).

The operator select carries `data-placeholder="Select Operator"` and its blank option is marked `data-hide-in-list`, so the blank only shows as the closed-state placeholder (the same as `HorillaSelect`). The single-choice and boolean value selects built by this view do the same, with the placeholder "Select Value". `partials/field_select_empty.html` (the field dropdown returned by `GetModelFieldChoicesView`) also marks its blank option `data-hide-in-list`.

---

## Value widget rendering rules (`_get_value_widget_html`)

If field/model cannot be resolved -> fallback text input.

Resolved field-type mapping:

- `ManyToManyField` -> multi-select (`_render_multiselect_input`)
- `ForeignKey` -> select options from related model (`_render_select_input`)
- choice fields -> select (`_render_select_input`)
- boolean -> boolean select (`True/False`)
- date -> date input
- datetime -> datetime-local input
- time -> time input
- integer/decimal -> number input (`step=0.01` for decimal)
- email/url/text -> specialized input/textarea
- default -> text input

### Synthetic (non-model) fields

When `field_name` isn't a real field on the resolved model (e.g. a `custom_fields` synthetic field like `cf_21`), `_get_value_widget_html` falls back to `_render_extension_value_widget(field_name, row_id, existing_value)` **before** giving up and rendering a plain text input:

1. calls `get_condition_field_widget_info(field_name)` (from the [condition-field extension registry](../../forms/condition_fields.md#condition-field-extension-registry)) — `None` means no extension owns the field, so the plain text-input fallback is used;
2. otherwise renders based on `widget_info["widget"]`:
   - `"select"` -> `_render_select_input(widget_info["choices"], ...)`
   - `"multiselect"` -> `_render_multiselect_input(widget_info["choices"], ...)`
   - `"number"` -> `_render_number_input(...)`
   - `"textarea"` -> `_render_textarea_input(...)`
   - anything else (including `"text"`) -> `_render_text_input(...)`

This is how a `custom_fields` Choice/Single Choice field ends up rendering a real dropdown with its configured options instead of a text box — `condition_widget.py` itself never imports `custom_fields`; it only consumes the generic extension interface.

### Special `between` handling

If operator is `between`:

- `DateField` -> two date inputs (`value_start_*`, `value_end_*`)
- `DateTimeField` -> two datetime-local inputs

The widget is rendered side-by-side in one container. (Not currently supported for synthetic/extension fields — `custom_fields` has no date-typed field.)

---

## 3) `GetModelFieldChoicesView`

```python
class GetModelFieldChoicesView(LoginRequiredMixin, View):
```

Endpoint for returning selectable model fields (usually for "field" dropdown in condition rows).

Route: `horilla_generics:get_model_field_choices`

### Input params

- `content_type` or `model` (content type id)
- `row_id`
- optional `field_name_pattern` (default `field_{row_id}`)
- optional filters:
  - `field_types=CharField,DateField,...`
  - `exclude_fields=a,b,c`
  - `exclude_choice_fields=true|false`
  - `only_text_fields=true|false`

### Selection logic

- resolves model via `HorillaContentType` -> model name -> app registry lookup
- iterates only forward model fields (`_meta.fields + _meta.many_to_many`)
- excludes defaults (`id`, audit fields, company, etc.) + custom excludes
- skips non-editable fields
- applies type and choice filters
- builds field choices list beginning with blank option

- appends `self.get_extra_field_choices(model)` (default `[]`, an extension point for fields that aren't model columns) when the request does not filter by `field_types` or `only_text_fields`, since such fields have no model field class

Returns rendered partial:

- `partials/field_select_empty.html`

The empty-select response (module changed, so the old field is gone) is passed through `append_condition_row_reset(...)`, so the row's operator and value are reset in the same response.

---

## `append_condition_row_reset(response, row_id, model_name, condition_model_str)`

Module-level helper exported from `views/helpers/__init__.py`. It appends out-of-band HTML to a field-choices response that clears the row's operator and value:

- `<div id="id_value_<row_id>_container" hx-swap-oob="innerHTML">` with a plain text input (`_render_text_input(row_id, "")`),
- the operator select from `_get_operator_oob_html(row_id, "", model_name, condition_model_str, "")` (generic operators, no field).

It returns the same `response` with the content extended. **Every view that swaps a condition row's Field select after the module changes must call it**, otherwise the old operator and value stay next to an empty field (and the new select's on-load request would send them back). `GetModelFieldChoicesView` and the Automations field choices view (`automations/views.py`) call it; any other condition field view can too.

```python
response = render(request, "partials/field_select_empty.html", {...})
return append_condition_row_reset(response, row_id, model_name, condition_model_str)
```

---

## Chips: one line and the "+n" pill (`static/assets/js/global.js`)

Multi-selects in filter and condition rows (`.filterMultiSelect`, `.conditionMultiSelect`) used to wrap their chips onto several lines. `collapseSelectChips(select)` keeps them on one line: it measures the Select2 container (minus `CHIP_CLEAR_WIDTH = 28` for the clear button and `CHIP_PILL_WIDTH = 44` kept for the pill), shows as many chips as fit (at least one), hides the rest with `display: none !important` (theme CSS sets `display` on chips) and appends a `+n` pill (`li.select2-selection__choice.more-chip`) whose `title` lists the hidden names. While the dropdown is open the container has the `select2-container--open` class and every chip is shown, so any of them can still be removed. It runs on `change`, `select2:select`, `select2:unselect`, `select2:open` and `select2:close`, and again 50 ms and 400 ms after every `htmx:afterSettle` because Select2 may initialise after the swap settles.

---

## Where it is used

Referenced by:

- `single_form_view.html`
- `partials/condition_row.html`
- dashboard/forecast condition templates
- `single_form_builder` helper internals
- generic URLs:
  - `/generics/remove-condition-row/<row_id>/`
  - `/generics/get-field-value-widget/`
  - `/generics/get-model-field-choices/`

---

## Example 1: field change -> value widget refresh

```html
<select
  name="field_0"
  hx-get="{% url 'horilla_generics:get_field_value_widget' %}"
  hx-target="#id_value_0_container"
  hx-swap="innerHTML"
  hx-vals='{"row_id":"0","model_name":"lead","condition_model":"leads.scoringrule"}'
  hx-include='[name="field_0"],[name="operator_0"],[name="value_0"]'>
</select>
```

Result:

- backend returns suitable input widget for selected field type,
- may also return OOB operator select update.

---

## Example 2: operator change (`between`)

When operator changes to `between`, request includes:

```text
row_id=0
field_0=close_date
operator_0=between
model_name=opportunity
```

Response widget becomes:

- `value_start_0` + `value_end_0` date/datetime pair.

---

## Example 3: populate field dropdown from content type

```html
<select
  name="model"
  hx-get="{% url 'horilla_generics:get_model_field_choices' %}"
  hx-target="#field-row-0-container"
  hx-vals='{"row_id":"0","exclude_choice_fields":"true"}'
  hx-swap="innerHTML">
  ...
</select>
```

Backend resolves selected content type and returns allowed field options.

---

## Notes

- HTML is built with Horilla HTML helpers from `horilla.utils.html` (`format_html`, `format_html_join`, `escape`) to reduce XSS risk.
- Many model-resolution paths iterate installed apps to locate model by name; this favors flexibility but requires unique model naming expectations.
- OOB operator replacement is intentionally limited to condition-model flows so generic filter behavior remains predictable.

- `GetModelFieldChoicesView` also catches `ValueError` and `TypeError` when looking up the module and passes the message `The selected module "<value>" is invalid.` to `partials/field_select_empty.html`, which shows it in the shared `error_box` below the empty select (nothing is shown when no error is given).

---

## Summary

`condition_widget.py` is the dynamic glue for condition-row UX: it adapts both field options and value/operator widgets in real time based on selected model field type, while keeping responses HTMX-friendly and reusable across many forms. For a field that isn't a real model column, it defers to the [condition-field extension registry](../../forms/condition_fields.md#condition-field-extension-registry) rather than falling straight back to a plain text input.


---

## Changes in v1.20.0 (week of 2026-12-07)

- `append_condition_row_reset` added; `GetModelFieldChoicesView` clears the row's operator and value after a module change.
- `GetFieldValueWidgetView` returns generic operators when no field is chosen yet.
- Many-to-many fields use the foreign key operators and value picker (see [filters.md](../../filters.md#many-to-many-fields)).
