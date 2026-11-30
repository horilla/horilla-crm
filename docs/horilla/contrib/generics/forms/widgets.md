# Form widgets (`horilla/contrib/generics/forms/widgets.py`)

## Purpose

`widgets.py` holds the form widgets shared across Horilla forms:

- `HorillaSelect` — the dropdown used for every single-choice field
- `PasswordInputWithEye`
- `RowFieldWidget`
- `CustomFileInput`
- `CheckboxGridSelectMultiple`
- `DayQuickFillWidget`
- `PhoneWidget` (with the `PHONE_COUNTRY_CODES` data it uses)

The widgets are re-exported from `horilla.contrib.generics.forms`, so callers import them from the package:

```python
from horilla.contrib.generics.forms import HorillaSelect, PhoneWidget
```

The matching form fields (`RowField`, `PhoneField`) and the forms themselves stay in `generics.py`.

---

## `HorillaSelect`

A `forms.Select` that gives every single-choice dropdown the same blank-option behaviour.

### Why it exists

A dropdown's blank choice used to come from several places that did not agree: Django's own `empty_label` / `include_blank`, `("", "---------")` entries written in form code, and per-form labels such as "Select Account". Combined they produced a doubled blank on some screens and different wording on others.

`HorillaSelect` decides the blank in one place. Form code does not add a blank choice to its list.

### What it renders

| Situation | Result |
|---|---|
| Optional field | One blank option, hidden from the opened list. The closed select shows the placeholder, and an "x" clears the value (`data-allow-clear="true"`) |
| Required field, no value yet | One blank option, hidden from the list, no "x" |
| Required field with a value | No blank option |
| The choices already hold several blanks | Only one is kept |
| The choices hold no blank | One is added (not for queryset fields, see below) |
| The blank has a meaningful label, such as "General (any model)" | It stays a normal listed choice, with no placeholder and no "x" |

A blank counts as a placeholder (and is hidden) when its label is empty, only dashes, or starts with "Select" or "Choose". Any other label is treated as meaningful.

The blank is hidden with `data-hide-in-list` on the `<option>`. The select2 default `templateResult` at the end of `static/assets/js/global.js` skips options carrying it. The ajax selects (`select2-pagination`) get `allowClear` instead and do not list a blank.

### Placeholder text

The closed select shows `data-placeholder`:

1. the placeholder the form already set on the widget (`attrs={"data-placeholder": ...}`),
2. else "Select <field label>", set by `HorillaFormMixin` (see `form_class_mixin.md`),
3. else "Select an Option".

### Default select2 class

If the caller passes no `class`, `HorillaSelect` uses `SELECT2_CLASS` (`"js-example-basic-single headselect"`), so the dropdown is initialised as select2 by `global.js`. A caller that passes its own `class` (for example `select2-pagination` for ajax selects) keeps it.

```python
from horilla.contrib.generics.forms import HorillaSelect

class MyForm(forms.Form):
    owner = forms.ModelChoiceField(
        queryset=User.objects.all(),
        required=False,
        widget=HorillaSelect(attrs={"data-placeholder": "Select Owner"}),
    )
```

### Queryset fields

A `ModelChoiceField` gets its blank from Django's `empty_label`. `HorillaSelect` hides and normalises that blank but does not add one when `empty_label=None`.

### Required attribute

Django only writes `required` when the first choice is blank. `HorillaSelect` supplies the blank itself, so it overrides `use_required_attribute` and a required field always keeps `required`.

### Where it is applied

- Explicitly: form code declares `HorillaSelect(...)` instead of `forms.Select(...)`.
- Automatically: for `HorillaModelForm` and `HorillaMultiStepForm`, `HorillaFormMixin.__getitem__` replaces a plain `forms.Select` that Django generated (and `django_countries`' `LazySelect`) with a `HorillaSelect` when the field is first rendered.
- Plain `forms.Form` / `forms.ModelForm` classes do not get the automatic replacement. Declare `HorillaSelect` on their select fields.

### Opting out

Use a plain `forms.Select` where the blank must stay a normal, selectable entry or a select2 placeholder is unwanted. Sub-widgets inside a `MultiWidget` (for example the row selects in `RowFieldWidget`) use a plain `forms.Select`.

### Helpers

- `is_placeholder_label(label)` — whether a blank label is only a placeholder.
- `normalize_blank_options(groups, *, required, has_value)` — collapses the blank options of Django's `optgroups` output.
- `EMPTY_CHOICE_LABEL` — `"---------"`, the label of the stored blank.
- `SELECT2_CLASS` — the default select2 class string.

---

## `PasswordInputWithEye`

Custom password widget that adds a built-in show/hide eye button.

- default CSS classes for consistent styling
- wraps the password input in a relative container
- injects a toggle button and an inline `togglePassword(...)` function
- swaps the eye icon between visible and hidden states
- when the form sets `keep_existing = True` (a value is already saved and never echoed back, see `HorillaModelForm`), the input shows the placeholder "Leave blank to keep current" and drops the HTML `required` attribute

Useful for forms that need a password visibility toggle without extra template code.

---

## `RowFieldWidget`

`MultiWidget` for rendering several logical subfields in one row (paired with `RowField` in `generics.py`).

- template: `forms/widgets/row_field_widget.html`
- built from a `field_configs` list
- supports `select` and `text` subwidgets (the select subwidget is a plain `forms.Select`)
- `decompress()` returns list values as is, otherwise one `None` per subwidget
- injects `field_configs` into the template context

---

## `CustomFileInput`

Enhanced file input widget:

- template: `forms/widgets/custom_file_input.html`
- adds `selected_filename` to the context
- extracts the filename from a `FieldFile` or a string path

Used by attachment forms for better file display.

---

## `CheckboxGridSelectMultiple`

`CheckboxSelectMultiple` subclass that renders options as a responsive grid of checkbox pills (`forms/widgets/checkbox_grid_select.html` / `checkbox_grid_option.html`). `input_type` is `None` so generic form templates do not mistake it for a single boolean switch; `create_option` still emits `type="checkbox"` per option.

---

## `DayQuickFillWidget`

UI-only helper that bulk-fills the per-day start/end time inputs.

- template: `forms/widgets/day_quick_fill.html`
- renders a start/end time pair, one checkbox per weekday and an "Apply" button
- nothing in it is submitted (the inputs carry no `name`); an inline script copies the chosen range into the `<day>_start` / `<day>_end` inputs of the ticked days
- `field_prefix` is what sits between `id_` and `<day>_start` / `_end` in those input ids
- use it with a non-model, `required=False` form field placed before the per-day fields

---

## `PhoneWidget` and `PHONE_COUNTRY_CODES`

Adds a country-dial-code selector next to a phone number text input. `PhoneField` (in `generics.py`) pairs with it and stores the combined result in the underlying `CharField` as `+XX NNNNNN`. No migration is required.

### `PHONE_COUNTRY_CODES`

Built at import time by `_build_phone_country_codes()` from the `phonenumbers` library (Google libphonenumber data):

- iterates `phonenumbers.SUPPORTED_REGIONS`
- deduplicates codes (for example +1 covers the US, Canada and several Caribbean territories)
- sorts numerically by dial code
- starts with a blank entry labelled `---` (`("", "---")`); the list is just the blank when `phonenumbers` is not installed

`PhoneWidget`, `PhoneField` and the mobile edit-record screen all use it.

### `PhoneWidget` (`MultiWidget`)

Renders a flex row with:

1. the code selector, a `HorillaSelect` with the `phone-country-code` class and the placeholder `+`. The blank entry is not listed, and the "x" lets the user clear a code they picked
2. a plain text input for the number

There is no per-field init script: the code select carries `js-example-basic-single`, so the app-wide `htmx:afterSwap` handler in `global.js` initialises it, scoped to the swapped content. If the code widget is a `HiddenInput`, only a wrapper with the hidden input and the number input is rendered.

`decompress(value)` splits a stored value such as `"+91 9876543210"` into `["+91", "9876543210"]`: it matches the longest known dial code first, falls back to splitting on the first space, and handles values stored without a code.

---

## Summary

`widgets.py` is the one place for Horilla's form widgets. `HorillaSelect` makes every dropdown behave the same way: one blank at most, never listed as a choice, a placeholder that fits the field, and an "x" to clear optional values.
