# Generic forms (`horilla/contrib/generics/forms/generics.py`)

## Purpose

`generics.py` is the shared form collection for multiple Horilla generic view features.

It includes forms/widgets for:

- Kanban/GroupBy configuration (`KanbanGroupByForm`, `GroupByForm`)
- Timeline span settings
- List column selection
- Saved filter list naming
- History date-range filtering
- Row-composed field rendering (`RowField`)
- Phone number field with country-code selector (`PhoneField`)
- Attachment create/edit (title/file/description)

This module holds forms and form fields. The widgets they use (`HorillaSelect`, `PhoneWidget`, `RowFieldWidget`, `PasswordInputWithEye`, ...) live in `widgets.py` — see `widgets.md`.

---

## Form classes at a glance

- `KanbanGroupByForm` (`ModelForm`)
- `GroupByForm` (`KanbanGroupByForm` subclass, several ordered fields)
- `TimelineSpanByForm` (`ModelForm`)
- `ColumnSelectionForm` (`Form`)
- `SaveFilterListForm` (`Form`)
- `HorillaHistoryForm` (`Form`)
- `HorillaAttachmentForm` (`ModelForm`)

Custom fields:

- `RowField`
- `PhoneField`

Widgets (`PasswordInputWithEye`, `RowFieldWidget`, `CustomFileInput`, `CheckboxGridSelectMultiple`, `DayQuickFillWidget`, `PhoneWidget`) moved to `widgets.py`; see `widgets.md`.

---

## `KanbanGroupByForm`

Backs the persisted group-by setting of the kanban board.

Model:

- `horilla.contrib.core.models.KanbanPreference` (renamed from `KanbanGroupBy`; the `view_type` column is gone)

Fields:

- `model_name` (hidden)
- `app_label` (hidden)
- `view_type` (hidden, **not a model field**: a declared `CharField(required=False)` that the shared settings template posts back so the view knows which settings are edited; initial value from data, initial or `"kanban"`)
- `field_name` (select, a `HorillaSelect`; see `widgets.md`), labelled "Field Name", now `required = True`

### Dynamic choice loading

In `__init__`:

- resolves model/app from posted data, initial values, or instance
- builds available group fields via `self._meta.model(model_name=..., app_label=...).get_model_groupby_fields(...)` (so a subclass with another model uses that model's mixin)
- respects `exclude_fields` / `include_fields` passed in kwargs
- uses thread-local request user for permission-aware filtering.

### Validation

`clean()` instantiates a temp instance of `self._meta.model` and calls model `clean()`:

- adds error to `field_name` if invalid
- ensures selected group-by field is legal for the target model.

---

## `GroupByForm`

```python
class GroupByForm(KanbanGroupByForm):
    class Meta:
        model = GroupByPreference
        fields = ["model_name", "field_name", "app_label"]
    field_name = forms.MultipleChoiceField(required=True, label=_("Group By"))
```

Form for the Group By list view's settings. One ordered multi-select: the first field is the main group, the rest nest under it. `clean_field_name` returns one comma separated string. A select's value order follows the option order, not the pick order, so the settings template posts the hidden `field_order` (comma separated names in pick order); the result is the names of `field_order` that are selected, in that order, followed by any other selected names, without duplicates. `GroupByFieldsMixin.clean()` then validates every comma separated name.

---

## `TimelineSpanByForm`

Backs timeline start/end field preferences.

Model:

- `horilla_core.models.TimelineSpanBy`

Fields:

- `model_name` (hidden)
- `app_label` (hidden)
- `start_field` (select)
- `end_field` (select)

Extra hidden fields:

- `main_url`
- `preserve_qs`

### Dynamic choice loading

In `__init__`:

- resolves model/app from data/initial/instance
- loads allowed date fields via:
  - `TimelineSpanBy(...).get_model_date_fields(user=...)`
- falls back to `[("", "---------")]` when no fields.

### Validation

`clean()` validates selected start/end through model `clean()` using a temp instance and current user context.

---

## `ColumnSelectionForm`

Used in list-column selector workflows.

Field:

- `visible_fields` (`MultipleChoiceField` with hidden-input widget)

### Initialization behavior

Accepts runtime kwargs:

- `model`, `app_label`, `path_context`, `user`, `model_name`, `url_name`

Build process:

1. derive model field candidates (`verbose`, `name`)
2. if model instance has `columns`, use those; else use model fields
3. load persisted visibility row from `ListColumnVisibility`
4. merge in custom/removed fields not in base candidates
5. sort choices by label
6. when bound data is present, read `visible_fields` from a local `form_data` copy (`getattr(self, "data", None)`), keep only names in the current choice set, write the sanitized list back, then assign `self.data = form_data`

Step 6 supports both `QueryDict` (`.getlist` / `.setlist`) and plain dict payloads. Invalid or stale field names submitted before choices are rebuilt are dropped so validation does not fail on removed columns.

This keeps the selector robust when columns evolve over time.

---

## `SaveFilterListForm`

Captures metadata when saving current filter state as named list.

Fields:

- `list_name` (required text)
- `model_name` (hidden)
- `main_url` (hidden optional)
- `saved_list_id` (hidden optional)
- `make_public` (checkbox)

Validation:

- `clean()` ensures `list_name` is non-empty after trim.

Used by helper views that create/update saved filter list definitions.

---

## `PasswordInputWithEye`

Moved to `widgets.py`; see `widgets.md`.

---

## `HorillaHistoryForm`

Date-range filter form for history screens (same options as the dashboard dropdown).

Fields:

- `date_range` (`CharField`) — `""`, `"all"`, `"custom"` or one of `DATE_RANGE_CHOICES` (`7`, `30`, `60`, `90` days); anything else fails `clean_date_range()`
- `date_from`, `date_to` (`DateField`) — used when `date_range == "custom"`

Methods:

- `is_filtering()` — True when the submitted values actually narrow the history
- `apply_filter(history_by_date, today)` where input is iterable of `(date, entries)` and `today` is the current day in the timezone the days are grouped in

Behavior:

- if form invalid or not filtering: returns original sequence
- `custom`: keeps days within `date_from`..`date_to` (either bound optional)
- `N` days: keeps days on or after `today - N days`.

Designed for history tab/list date narrowing.

---

## `RowField`

`MultiValueField` for rendering several logical subfields in one row. It pairs with `RowFieldWidget` (see `widgets.md`).

- builds the subfields from the same `field_configs` as the widget
- sets `is_row_field = True`
- `compress()` returns the raw `data_list` (no custom merge logic)

Useful when the UI needs grouped controls that still post as one logical field.

---

## `CustomFileInput` and `CheckboxGridSelectMultiple`

Moved to `widgets.py`; see `widgets.md`.

---

## `PhoneField`

Pairs with `PhoneWidget` (see `widgets.md`): a country-dial-code selector next to a phone number text input, storing the combined result in the underlying `CharField` as `+XX NNNNNN`. **No migration required** — the model field type is unchanged.

The dial-code choices come from `PHONE_COUNTRY_CODES` (in `widgets.py`), built with the `phonenumbers` library. **Dependency:** `pip install phonenumbers`

### Behaviour

- wraps `ChoiceField` (dial code) + `CharField` (number)
- both sub-fields are `required=False`
- **`compress(data_list)`**: combines `["+91", "9876543210"]` → `"+91 9876543210"`, returns empty string if both are blank

### Usage

`PhoneField` is applied automatically by `HorillaFormMixin._apply_phone_fields()` — see `form_class_mixin.md` for the auto-detection behavior and subclass override options.

Manual usage when needed:

```python
from horilla.contrib.generics.forms import PhoneField

class MyForm(HorillaModelForm):
    work_phone = PhoneField(label="Work Phone", required=False)
```

---

## `HorillaAttachmentForm`

Model form for `HorillaAttachment`.

Fields:

- `title`
- `file`
- `description`
- `is_pinned`

Widget setup:

- `title`: styled text input
- `file`: `CustomFileInput` (hidden input style)
- `description`: `HorillaSummernoteWidget` (from `forms/rich_text.py`, `"full"` preset) with `height` and `styleTags` overrides

The widget's `format_value()` double-escapes `&lt;`/`&gt;` in saved HTML so the inplace editor does not decode them on load.

### Inline mode (`HorillaAttachmentForm(inline=True)`)

The Notes and Attachments tab builds the form with `inline=True`:

- `title` is optional, has no label and shows the placeholder "Title (optional)"
- when editing in place (`instance.pk`), `is_pinned` is removed and the title input starts empty unless the stored title was typed (`show_title`)
- `description` uses `HorillaSummernoteWidget(preset="chatter")` with the editor direction set to `rtl` for right-to-left languages
- `file` is a hidden `FileInput`; when the entry already has a file, a hidden `remove_file` field is added
- `clean()` stores `None` for a blank title; a blank title needs a note or a file, otherwise `description` gets "Write a note or attach a file to log it."

### Uploaded file checks

`clean_file()` (module-level helpers `ATTACHMENT_MAX_SIZE`, `ATTACHMENT_ALLOWED_EXTENSIONS`, `_content_matches_extension`) validates a new upload before it is stored:

- **Size**: 25 MB (`25 * 1024 * 1024`) or less, else `ValidationError("File is too large. Maximum size is %(mb)s MB.", code="file_too_large")`.
- **Extension** (lower case, from the file name): one of `pdf, doc, docx, xls, xlsx, ppt, pptx, txt, csv, zip, png, jpg, jpeg, gif, webp`, else "This file type is not allowed." (`file_type_not_allowed`).
- **Content** must match the extension, else "The file content does not match its extension." (`file_content_mismatch`). The first 2048 bytes are read and the stream is rewound afterwards:

| Extension | Rule |
|-----------|------|
| `pdf` | `%PDF-` appears in the first 2048 bytes |
| `doc`, `xls`, `ppt` | starts with the OLE header `D0 CF 11 E0 A1 B1 1A E1` |
| `zip` | `zipfile.is_zipfile()` |
| `docx`, `xlsx`, `pptx` | a real zip containing `[Content_Types].xml` and an entry under `word/`, `xl/` or `ppt/` respectively |
| `png`, `jpg`, `jpeg`, `gif`, `webp` | opens with Pillow, `verify()` passes, and the format is `PNG`, `JPEG`, `JPEG`, `GIF`, `WEBP` respectively |
| `txt`, `csv` | no NUL byte in the first 2048 bytes |

Only a new upload is checked: `False` (clear) and the stored `FieldFile` of an unchanged entry are not `UploadedFile` instances and are returned as they are.

**Durable XSS control** is on the model: `HorillaAttachment.save()` runs `sanitize_plain_text(title)` and `sanitize_html(description)` — see [attachments.md](../views/attachments.md#xss-sanitization-on-save).

### Shared rich text widget (`forms/rich_text.py`)

`HorillaSummernoteWidget(preset="full", settings=None, attrs=None)` subclasses `SummernoteInplaceWidget` and is the single Summernote setup used by the attachment, mail template, notification template and notes forms. `preset` selects a key of `TOOLBAR_PRESETS` (`"full"`, `"basic"`) and a default height (`PRESET_HEIGHTS`); `settings` overrides any Summernote option. The textarea gets `data-richtext="true"` so the shared `horilla_richtext.js` helpers (sync, setContent, saveCursor, insertText, destroy) can find it. Non-Django forms (send mail) use the `{% rich_text_editor %}` tag.

---

## Thread-local request usage

Some forms (`KanbanGroupByForm`, `GroupByForm`, `TimelineSpanByForm`) use:

- `horilla_utils.middlewares._thread_local`

to access current request/user in form init/validation for permission-aware choice generation and model clean behavior.

---

## Integration points in views

Common consumers:

- `views/helpers/kanban_groupby.py` -> `KanbanGroupByForm` / `GroupByForm`
- `views/helpers/timeline_settings.py` -> `TimelineSpanByForm`
- `ColumnSelectionForm` is no longer used by `views/helpers/list_column.py` (the list picker is now a `FieldSelectorView`); the Field Management custom-field extension still wraps it
- `views/helpers/filter_list.py` -> `SaveFilterListForm`
- history views/tabs -> `HorillaHistoryForm`
- attachment views -> `HorillaAttachmentForm`

---

## Caveats and notes

- Several forms depend on runtime kwargs/context; creating them without expected kwargs may produce empty choices.
- Inline JS in `PasswordInputWithEye.render()` (see `widgets.md`) can duplicate function definition if widget rendered multiple times on one page.
- `ColumnSelectionForm` mutates bound `self.data` to sanitize invalid `visible_fields` after choices are built; the read/copy/write path uses a local `form_data` variable. Useful for debugging posted payloads when columns change between requests.
- `HorillaAttachmentForm` description escaping lives in the widget's `format_value()` and is editor-load only; persisted content is sanitized in `HorillaAttachment.save()`.
- `PhoneWidget` renders no per-field script; its code select is initialised by the app-wide `htmx:afterSwap` handler in `global.js`, so forms with several phone fields (e.g. Contact with `phone`, `secondary_phone`, `assistant_phone`) do not collide.
- `PHONE_COUNTRY_CODES` (in `widgets.py`) is built once at module import time. If `phonenumbers` is not installed the list degrades to the blank entry only.
- Stored phone values created before this widget was introduced (plain numbers without a country code) are handled gracefully — `decompress()` places the raw value in the number sub-field and leaves the code selector blank.

---

## Summary

`generics.py` is the form utility backbone for many Horilla generic view features. It combines configuration forms, selection/filter helpers, reusable widgets, and attachment/history utilities with runtime-aware initialization and validation tailored to dynamic HTMX-driven interfaces.

---

## Changes in v1.20.0 (week of 2026-12-07)

- `KanbanGroupByForm` now targets `KanbanPreference` and has no `view_type` model field; `GroupByForm` added; `field_name` required.
- `HorillaAttachmentForm.clean_file` added (size, extension, content checks).
