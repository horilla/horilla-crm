# Field selector (`horilla/contrib/generics/views/helpers/detail_field.py`)

## Purpose

Every "pick and order the fields shown here" dialog in the gear menu runs on one class, `FieldSelectorView`. It owns the whole flow: find the model, read the scope, build the modal context, save, reset, and refuse a save that leaves too few fields. The list, detail, split view and kanban card pickers are thin subclasses that only say **where the selection is stored** and **which fields are offered**.

| Gear menu action | Subclass | File | Stored in | Minimum fields |
|------------------|----------|------|-----------|----------------|
| List Fields | `ListColumnSelectFormView` | `list_column.py` | `ListColumnVisibility.visible_fields` | 1 |
| Split View Fields | `SplitColumnSelectorView` | `detail_field.py` | `SplitViewFieldVisibility.details_fields` | 5 |
| Kanban Card Fields | `KanbanCardFieldSelectorView` | `detail_field.py` | `KanbanPreference.card_fields[view class name]` | 2 (a header and one more) |
| Detail view "change fields" | `DetailFieldSelectorView` | `detail_field.py` | `DetailFieldVisibility.header_fields` / `details_fields` | 3 in the header, 5 in the details |

(The "Kanban Group By" action is a different dialog, see [kanban_groupby.md](kanban_groupby.md).)

All of them share one template, `field_selector_modal.html`, except the detail picker, which keeps `add_field_to_detail.html` (two sections, same box headings and error box).

The old `add_column_to_list.html` and `add_column_to_split.html` templates and the `SaveDetailFieldsView`, `ResetDetailFieldsView` and `ResetColumnToDefaultView` classes no longer exist. The URL names are unchanged and point at the shared views (see [Routes](#routes)).

---

## Models that store a selection

All per-user view settings inherit one abstract base, `UserViewPreference` (`horilla/contrib/core/models/user_preference.py`):

| Field | Definition |
|-------|------------|
| `user` | `ForeignKey(AUTH_USER_MODEL, on_delete=CASCADE, related_name="%(class)s_set")` |
| `model_name` | `CharField(max_length=100)` |
| `app_label` | `CharField(max_length=100)` |
| `all_objects` | plain `models.Manager()` |

`related_name="%(class)s_set"` and `CASCADE` replace the old per-model related names (`list_column`, `detail_field_visibility`, `kanban_column`) and `PROTECT`, so a user who has saved views can now be deleted: the settings go with the user.

| Model | File | Extra fields | `unique_together` |
|-------|------|--------------|-------------------|
| `ListColumnVisibility` | `core/models/visibility.py` | `url_name`, `visible_fields`, `context`, `removed_custom_fields` | (unchanged) |
| `DetailFieldVisibility` | `core/models/visibility.py` | `url_name` (default `""`), `header_fields`, `details_fields` | (unchanged) |
| `SplitViewFieldVisibility` (new) | `core/models/visibility.py` | `details_fields` = `[[verbose_name, field_name], ...]` | `user, app_label, model_name` |
| `KanbanPreference` (renamed from `KanbanGroupBy`) | `core/models/filters.py` | `field_name` (blank allowed), `card_fields` (JSON dict) | `model_name, app_label, user` |
| `GroupByPreference` (new) | `core/models/filters.py` | `field_name` (comma separated, ordered) | `model_name, app_label, user` |

`KanbanPreference` and `GroupByPreference` also mix in `GroupByFieldsMixin` (`core/models/group_by_mixin.py`), which holds `get_model_groupby_fields()`, `clean()` and `save()`: only a choices `CharField` or a `ForeignKey` that is `editable`, not `country`, not `company` (unless "all companies" is on) and not hidden by field permission can be grouped by; `clean()` validates every comma separated name; `save()` deletes the user's existing row for the model first, so there is one row per user and model.

`KanbanGroupBy` lost its `view_type` column. The Group By page now has its own table (`GroupByPreference`), and split view fields no longer borrow `DetailFieldVisibility` rows with `url_name="split_view"`.

All of these are `@permission_exempt_model`, registered in `core/admin.py`, and `SplitViewFieldVisibility` is also in `core/registration.py`. `KanbanPreference` and `GroupByPreference` are in the dependency exclusions of `delete_mixins.py`; `sync_db`'s app-label update covers the renamed and new models.

### Existing data

Two migrations keep saved settings:

- `core/migrations/0017_user_view_preferences.py` creates `SplitViewFieldVisibility` and `GroupByPreference`, renames the kanban table, adds `card_fields`, and copies the `split_view` rows and the `group_by` rows into the new tables. Nothing is deleted there.
- `core/migrations/0018_cleanup_user_view_preferences.py` runs in its own transaction (PostgreSQL refuses to alter a table written to in the same transaction) and removes the copied rows, drops `view_type` from the unique key and then the column. It is reversible: the old rows are restored from the new tables.

### Hidden fields leave the split selection

`clear_column_visibility_cache_on_permission_change` (`core/signals.py`) already removed a field set to "hidden" from the saved list and detail selections. It now does the same for every `SplitViewFieldVisibility` row of that user (matching `model_name` or the meta model name), removing the field and `get_<field>_display`.

---

## `FieldSelectorView`

```python
@method_decorator(htmx_required, name="dispatch")
class FieldSelectorView(LoginRequiredMixin, View):
```

Template `field_selector_modal.html`. HTMX only, login required.

### Class settings

| Attribute | Default | Meaning |
|-----------|---------|---------|
| `template_name` | `"field_selector_modal.html"` | Modal template. |
| `visibility_model` | `None` | A `UserViewPreference` subclass that stores the selection. |
| `fields_attr` | `"details_fields"` | Attribute on the row holding `[[verbose_name, field_name], ...]`. |
| `selector_url_name` | `""` | URL name the modal posts back to (`reverse()`d into `selector_url`). |
| `modal_title` | `""` | Modal heading. |
| `include_custom_fields` | `True` | Append Field Management custom fields (`cf_*`). |
| `view_key` | `""` | Which concrete view (for example one tab of a tabbed page) the selection is for. |
| `min_visible` | `1` | Fewest fields a save needs. |
| `min_visible_message` | `None` | Overrides the generated "Select at least N fields to display." text. |
| `excluded_fields_attrs` | `("base_excluded_fields", "excluded_fields", "split_excluded_fields")` | Attributes of the excluded-fields view class that also hide fields here. |
| `form_selector` | `"#fieldSelectorForm"` | CSS selector of the form that is swapped in place to show a save error. |
| `requires_url_name` | `False` | List and detail pickers set this: the selection is scoped to a URL name. |
| `reset_only` | `False` | Set by `as_view(reset_only=True)`. |

### Hooks (override in a subclass)

| Method | Default | Purpose |
|--------|---------|---------|
| `_saved_fields(visibility, model)` | `getattr(visibility, fields_attr)` or `[]` | The saved pairs on a row. |
| `_saved_queryset(request, model)` | rows of `visibility_model` for user, `app_label`, `model._meta.model_name` | The user's saved row(s). |
| `_save_selection(request, model, fields)` | `get_or_create` the row, set `fields_attr`, save | Persist. |
| `_reset_selection(request, model)` | delete `_saved_queryset` | Forget the selection. |
| `_default_names(request, model, all_fields)` | every selectable field | Names shown when nothing is saved. |
| `_selectable_fields(request, model)` | see below | The offered fields. |
| `_clean_selection(request, model, names)` | keep posted names that are selectable, with their labels | Turn posted names into pairs. |
| `_field_icon(model, field_name)` | `""` | Font Awesome class shown at the end of a row. |
| `_slot_labels(model)` | `[]` | Labels of the leading visible rows that have a fixed role (Header, Sub Title). |
| `_max_visible(model)` | `None` | Most fields the user may show. |
| `_excluded_fields_view_class(model)` | the registered `HorillaDetailView` for the model | View class whose exclude attributes also hide fields. |
| `_load_scope(data)` | reads `view_key` and `url_name` | Read the scope from GET or POST. |
| `_scope_missing()` | `requires_url_name and not url_name` | True when the scope is incomplete. |
| `_saved_response()` | `ScriptResponse(extra="closeModal();", reload=True)` | Response after a save. |
| `_reset_response()` | `ScriptResponse(close=True, reload=True)` | Response after a reset. |
| `_required_count(request, model)` | `min_visible`, or fewer if the model offers fewer | The minimum applied to a save. |
| `get_context_data()` | see below | The modal context. |
| `form_valid(form=None)` | see below | The save (the argument is unused). |

### Which fields are offered (`_selectable_fields`)

Model fields that are `Field` instances with a `verbose_name`, `editable`, and not in the exclusion set, then filtered by `filter_hidden_fields(request.user, model, ...)`.

The exclusion set is `id`, `created_at`, `updated_at`, `history`, `is_active`, `additional_info`, `created_by`, `updated_by`, everything in `PICKER_EXCLUDED_FIELDS` (credentials and login metadata, from `user_picker.py`), `is_superuser`, `company` unless `show_all_companies` is in the session, plus every attribute listed in `excluded_fields_attrs` on the excluded-fields view class and its `pipeline_field`. When `include_custom_fields` is true, Field Management definitions are appended as `[label, custom_field_form_name(defn)]`; a missing Field Management app is ignored.

### Modal context (`get_context_data`)

| Key | Meaning |
|-----|---------|
| `app_label`, `model_name` | Scope of the selection. |
| `view_key` | Kanban view class name (empty elsewhere). |
| `visible_fields` | `[label, name, icon, slot]` rows: the saved fields that are still selectable, else `_default_names`, cut to `_max_visible`. `slot` is the Header / Sub Title label of that position. |
| `available_fields` | Every other selectable field as `[label, name, icon, ""]`. |
| `has_custom_visibility` | True when something is saved (shows "Reset to Default"). |
| `slot_labels` | JSON list of the slot labels (read by the JS). |
| `max_visible` | The limit, or `""`. |
| `selector_url`, `modal_title` | Post target and heading. |

The template also accepts `form_target`, `form_swap`, `model_name_value`, `reset_url`, `reset_vals` and `exclude_fields`; the list picker supplies them (see [list_column.md](list_column.md)).

### Request flow

- `GET` `app_label`, `model_name` (a dotted `app.Model` has its prefix stripped, quotes are stripped), optional `view_key` and `url_name`. An unknown model or a missing scope returns an inline red error snippet with status 200, so the modal still shows it.
- `POST`: an unknown model or missing scope returns `400`. `reset_only` or a posted `reset` calls `_reset_selection` and `_reset_response()`. Otherwise `form_valid` runs.

### Saving: `form_valid`

1. Read the posted `visible_fields` (ordered, repeated) and run `_clean_selection`; unknown names are dropped.
2. `required = _required_count(...)`. If fewer fields were posted, **nothing is saved** and the modal is redrawn (below).
3. Cut to `_max_visible` when there is a limit.
4. `_save_selection`, then `_saved_response()`.

### Refusing a save (`_empty_selection_response`)

The previous behaviour saved an empty list: the next load of a list failed with a 500 because the row template reads the first column, and the detail dialog read an empty section as "nothing saved" and showed the full defaults. Now the response re-renders the open modal with the fields **as submitted** (`_show_empty`) and the message in the shared error box above Save (`{% error_box error extra_attr="data-field-error" %}`). The response carries `HX-Retarget: <form_selector>`, `HX-Reswap: outerHTML` and `HX-Reselect: <form_selector>`, so only the form is replaced and the dialog stays open.

Messages: `"Select at least one field to display."`, `"Select at least %(count)d fields to display."`, or `min_visible_message`. The count is `min(min_visible, number of selectable fields)`, so a model that offers fewer fields than the minimum can still be saved.

---

## Subclasses

### `SplitColumnSelectorView`

```python
class SplitColumnSelectorView(FieldSelectorView):
    visibility_model = SplitViewFieldVisibility
    fields_attr = "details_fields"
    selector_url_name = "generics:split_column_selector"
    modal_title = _("Split View Fields")
    min_visible = 5
```

`HorillaDetailView.get_split_field_visibility()` reads `SplitViewFieldVisibility` for the user and model (the `SPLIT_VISIBILITY_URL_NAME` constant is gone).

### `KanbanCardFieldSelectorView`

```python
class KanbanCardFieldSelectorView(FieldSelectorView):
    visibility_model = KanbanPreference
    fields_attr = "card_fields"
    selector_url_name = "generics:kanban_card_field_selector"
    modal_title = _("Kanban Card Fields")
    include_custom_fields = False
    excluded_fields_attrs = ("exclude_kanban_card_fields", "exclude_columns")
    min_visible = 2
    max_body_fields = 5
```

Behaviour that differs from the base:

- **Row lookup.** `KanbanPreference` stores `model.__name__` (`"Lead"`), not `_meta.model_name`, so `_saved_queryset` filters on `model.__name__`.
- **One entry per view class.** `card_fields` is `{"ViewClassName": [[verbose_name, field_name], ...]}`. The key is `view_key` (posted by the page), else the name of the registered kanban view for the model (`_card_key`). A tabbed page such as Activities therefore has its own card fields per tab.
- **Save without touching the group field.** `KanbanPreference.save()` replaces the row and validates the group field, so `_save_selection` updates the JSON directly: `queryset.update(card_fields=mapping)`, or, when the user has no row yet, `bulk_create` a row with `field_name=""` (the view's default group then applies). `_reset_selection` pops this view's key and deletes the row only when no other card selection and no group field remain.
- **Which view is customised.** `_excluded_fields_view_class` walks `HorillaKanbanView.__subclasses__()` recursively for a class whose `__name__ == view_key` and whose `model` is the model, else falls back to `HorillaKanbanView._view_registry[model]`.
- **Defaults.** `_default_names` are the view's own `columns`, resolved by instantiating the view class (a field name becomes the model verbose name) and kept when they are selectable; with no usable columns every selectable field is the default.
- **Computed columns.** `_selectable_fields` adds the view's own columns that are not concrete model fields (for example `("Name", "get_full_name")`), because a card may use them as the header, and drops a model field whose label equals a computed column's label (so "Start Date" is not offered twice). A concrete model field that was excluded on purpose is not re-added.
- **Excludes.** Besides the normal set, a kanban view can hide fields from this picker with an optional `exclude_kanban_card_fields` attribute (no view in the repository sets it today) or `exclude_columns`. The Activities kanban tabs set `exclude_columns` from `ACTIVITY_TYPE_EXCLUDED_FIELDS` (see [Activities](#activities-per-type-fields)).
- **Slots and limit.** `_slot_labels` returns `["Header", "Sub Title"]`, or `["Header"]` when the view has `show_subtitle = False`. `_max_visible` is `len(slot labels) + max_body_fields`, so a card shows at most 5 body fields after the header (and sub title). `_field_icon` is `get_field_icon(model, name)`.
- **Minimum.** `min_visible = 2` with the message "Select at least two fields: a header and one more field."

### `DetailFieldSelectorView`

See [detail_field.md](detail_field.md). It is a `FieldSelectorView` with `requires_url_name = True`, `modal_title = "Detail Fields"`, `form_selector = "#detailFieldSelectorForm"`, `min_header_fields = 3` and `min_details_fields = 5`. A section needs `min(minimum, fields it offers)` fields, and a refusal reports `"Header needs at least 3 fields."` / `"Details needs at least 5 fields."` in one message.

### `ListColumnSelectFormView`

See [list_column.md](list_column.md). It is a `FieldSelectorView` (no longer a `FormView`).

---

## Routes

| URL name | Path | View |
|----------|------|------|
| `generics:column_selector` | `column-selector/` | `ListColumnSelectFormView` |
| `generics:reset_columns_to_default` | `reset-columns-to-default/` | `ListColumnSelectFormView.as_view(reset_only=True)` |
| `generics:detail_field_selector` | `detail-field-selector/` | `DetailFieldSelectorView` |
| `generics:save_detail_fields` | `save-detail-fields/` | `DetailFieldSelectorView` |
| `generics:reset_detail_fields` | `reset-detail-fields/` | `DetailFieldSelectorView.as_view(reset_only=True)` |
| `generics:split_column_selector` | `split-column-selector/` | `SplitColumnSelectorView` |
| `generics:kanban_card_field_selector` | `kanban-card-field-selector/` | `KanbanCardFieldSelectorView` |

The kanban card picker is opened from the navbar with `hx-vals='js:{view_key: kanbanActiveViewKey()}'`.

---

## Front end (`static/assets/js/global.js`, `field_selector_modal.html`)

- **Sortable lists.** `initColumnSelectorSortable()` makes the available and visible lists draggable (SortableJS, group `column-fields`). The visible list's `put` function refuses a drop when `data-max-visible` is reached and the drag comes from the other list.
- **Rows.** Each `<li>` carries `data-field-name`, `data-verbose-name` and `data-icon`. A row shows a grip, the label, an optional slot pill (`data-slot-badge`) and the Font Awesome icon at the far end (`data-field-icon`, `ms-auto`). `columnLiRow()` rebuilds a row when it moves between lists and keeps the icon.
- **Slot pills.** `refreshSlotBadges(visibleList)` writes the labels from `data-slot-labels` (`["Header","Sub Title"]`) onto the first visible rows, so the pill follows the position as rows are reordered.
- **Body counter.** `refreshVisibleCount()` fills `#visibleFieldCount` with `(Body: x / y)` where `y = max - slots`. It turns red (`text-red-600 font-medium`) when full, so a refused drop is understood. Only shown when `max_visible` is set.
- **Hidden select.** The form posts a hidden `<select name="visible_fields" multiple>` kept in the visible list's order.
- **Search.** Both lists have a search box (`data-filter-list`).
- **Active kanban tab.** `window.kanbanActiveViewKey()` returns the `data-class-name` of the visible `#kanbanview` board, so each tab's picker posts its own `view_key`.

---

## Examples

### Save kanban card fields for the Leads board

```text
POST /generics/kanban-card-field-selector/
app_label=leads
model_name=lead
view_key=LeadKanbanView
visible_fields=title
visible_fields=email
visible_fields=contact_number
visible_fields=annual_revenue
```

Stored as `KanbanPreference.card_fields = {"LeadKanbanView": [["Title","title"], ["Email","email"], ...]}`. The board's header is `title`; `email` is the sub title only when the view has `show_subtitle = True`, which `LeadKanbanView` turns off, so there `email`, `contact_number` and `annual_revenue` are the icon rows.

### Refused save

Posting only `visible_fields=title` to the kanban card picker redraws the form with "Select at least two fields: a header and one more field." and saves nothing.

### Adding a new picker

```python
class MyViewFieldSelectorView(FieldSelectorView):
    visibility_model = MyViewFieldVisibility      # subclass of UserViewPreference with a JSON field
    fields_attr = "fields"
    selector_url_name = "myapp:my_selector"
    modal_title = _("My View Fields")
    min_visible = 3
```

Mount it twice: once normally, once with `as_view(reset_only=True)` for the reset button.

---

## Activities: per-type fields

One `Activity` model serves tasks, meetings, calls and events, and each type's list tab and kanban tab is a separate view. `horilla/contrib/activity/type_fields.py` defines `ACTIVITY_TYPE_EXCLUDED_FIELDS` (keys `task`, `meeting`, `log_call`, `event`): `activity_type` plus every field exclusive to another type (for example `meeting_url` for tasks, `call_type` for meetings). The list tabs (`exclude_columns = ACTIVITY_TYPE_EXCLUDED_FIELDS[...]` in `views/list_view/global_views.py`) and the kanban tabs (`views/core.py`) both use it, so each picker only offers the fields of its own type.

The per-type kanban classes are built by a factory (`_make_type_kanban_view`) that renames each class to its `view_id` (`_TypeKanbanView.__name__ = view_id`), so every tab has a different `card_fields` key. The meeting kanban's column list now includes `meeting_host` (the card shows the host), and saving an activity that was edited from a kanban card (`views/create_view/activity.py`) closes the modal and refreshes the tab: it clicks the `#tab-kanban-*` tab button when present, else the `#tab-*` button, else `#reloadButton`.

---

## Notes

- The picker never saves an unknown field name: `_clean_selection` keeps only offered fields (the list picker is the exception, see [list_column.md](list_column.md)).
- Field permissions are applied when the picker is built and again when a kanban board reads the saved card fields, so a field hidden later disappears from the card.
- A picker row for a field with a declared icon shows that icon; see [FIELD_ICONS](../../methods.md#get_field_icon).
