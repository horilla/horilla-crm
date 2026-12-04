# Kanban view (`horilla/contrib/generics/views/kanban.py`)

## Purpose

`HorillaKanbanView` is the generic HTMX kanban board view built on top of `HorillaListView`.

It provides:

- grouping into columns by a selected field (Choice or ForeignKey),
- per-user persisted group-by preference via `KanbanGroupBy` (`view_type="kanban"`),
- drag/drop item move across columns with permission checks,
- optional drag/drop column reorder (ForeignKey groups with related `order` field),
- column-level pagination ("load more"),
- consistent filtering/search behavior by reusing `get_queryset()`.

---

## Class: `HorillaKanbanView`

- Decorator: `@method_decorator(htmx_required, name="dispatch")`
- Base: `HorillaListView`
- Template: `kanban_view.html`

### Core attributes

| Attribute | Default | Meaning |
|-----------|---------|---------|
| `group_by_field` | `None` | Fallback group field if user has no saved setting. |
| `paginate_by` | `30` | Items per column page. |
| `group_expand_fields` | `()` | Foreign-key group fields (for example `lead_status`, `stage`) that always list every related record as a column. |
| `MAX_EMPTY_COLUMNS_RELATED` | `100` | Above this many related records, a foreign-key grouping lists only the records that have cards (unless the field is in `group_expand_fields`). |
| `filterset_module` | `filters` | Filter module convention used by list base class. |
| `kanban_attrs` | `None` | Per-card HTMX attrs (often includes `{get_detail_url}` patterns). |
| `height_kanban` | `None` | Optional board height class/style passed to template. |
| `kanban_order_by` | `-updated_at` | Item order inside each column; falls back to `-id` if model has no `updated_at`. |

### View registry

`__init_subclass__` auto-registers subclasses:

- `HorillaKanbanView._view_registry[model] = subclass`

This powers helper endpoints like `kanban_load_more` and update routes that need to instantiate the model-specific view class.

---

## Dispatch and model resolution

`dispatch()`:

1. Anonymous users: `login_redirect(request)` (302, or 204 + `HX-Redirect` for HTMX).
2. Resolves `self.model` from URL kwargs (`app_label`, `model_name`) or POST `model_name`.
3. Validates model exists; raises **`HttpNotFound`** (`horilla.web`) for invalid pair.
4. Raises `ImproperlyConfigured` if no model is available.

This allows one generic update endpoint to work across many model-specific kanban subclasses.

---

## Permissions for drag/drop

`can_user_modify_item(item)` allows move when:

- user has `change_<model>` permission, or
- user has `change_own_<model>` and matches any model `OWNER_FIELDS` FK value, or
- user has `change_own_<model>` and `user_has_granted_access(item, user, "change")` returns `True` — the per-instance [granted-access hook](list.md#granted-access-per-model-opt-in-beyond-owner_fields) (e.g. an `Opportunity` team member with sufficient `opportunity_access`), checked after the `OWNER_FIELDS` loop fails to match.

If not allowed, the move endpoint queues an error message and returns `_kanban_rejected_response()` (see below). The column-order endpoint returns a reload script.

Cards open their record when clicked anywhere on the card (the click is handled in the board's JS, not by a link on the title).

---

## POST operations

`post()` routes based on payload:

- `item_id` + `new_column` -> `update_kanban_item()`
- `column_order` -> `update_kanban_column_order()`
- else -> parent `post()`

### 1) `update_kanban_item`

Used when dragging a card to another column.

Required POST fields:

- `item_id`, `new_column`, `app_label`, `model_name`, `class_name`

Flow:

1. Recreate model-specific view instance from `_view_registry`.
2. Resolve model via **`horilla.apps.apps.get_model()`** (kanban base and overrides such as `AcivityKanbanView` use the Horilla re-export, not `django.apps`).
3. Resolve effective group field via `get_group_by_field()`.
4. Permission check with `can_user_modify_item`.
5. Update group field:
   - **Choice**: accepts raw choice key or label (label reverse-mapped),
   - **ForeignKey**: accepts related pk or `"none"` for nullable; type checks use **`horilla.db.models.ForeignKey`** where needed.
6. Save item.
7. Queue a success message such as "Lead Status changed from New to Qualified." (`"%(field)s changed from %(old)s to %(new)s."`, choice values shown by label, an empty value as "None").
8. Return only the message markup (`<div class="message" data-level=... data-message=...>`) with `HX-Retarget: #messages-container` and `HX-Reswap: innerHTML`. The board is **not** re-rendered: the card was already moved in the browser and `global.js` updates both column counts (`adjustKanbanColumnCount`). The global `afterSwap` handler shows the toast.

A registered view that overrides `update_kanban_item()` (see Activity kanban below) is called instead of this flow.

#### Refused moves (`_kanban_rejected_response`)

When the user may not modify the item, or the item's company differs from the target column's company (foreign-key columns), the error is queued and `_kanban_rejected_response(request)` returns the message markup with `HX-Trigger: kanbanMoveRejected` plus the same retarget/reswap headers. `global.js` remembers the last move (`lastKanbanMove`) and, on that event, puts the card back in its old column and restores both counts. The page is not reloaded.

### Activity kanban override

`AcivityKanbanView` (activity app) overrides step 9: after saving a drag-drop status change it returns a reload script (`$('#reloadButton').click()`) instead of re-rendering kanban blocks, because one registry entry serves all activity types while tabbed UIs filter to a single type. See [activity.md — Kanban views](../activity/activity.md#kanban-views-viewscorepy).

### 2) `update_kanban_column_order`

Used when reordering columns themselves (not cards).

Works only when:

- current group field is `ForeignKey`, and
- related model has an `order` field.

Flow:

1. Parse `column_order` JSON list.
2. The user needs `change_<related model>` on the stage model, otherwise an error message and a reload script are returned. Use `transaction.atomic()` with temporary offset (`max(order)+1000`) to avoid unique order collisions. In `kanban.py`: `from horilla.db import transaction` under `# First party imports (Horilla)`; `IntegrityError` stays `from django.db` in the Django block.
3. Assign temporary order, then compact to 1..N in requested order.
4. Return only the message "Stage order updated successfully." (same retarget/reswap headers as a card move); the board is not re-rendered and `HX-Push-Url` is not set.

Returns 400 for invalid shape or unsupported field type, 500 for server errors.

---

## Group-by field selection

Same pattern as group-by view, but scoped to kanban settings (`view_type="kanban"`):

- `_get_kanban_exclude_include_fields()`
- `_get_allowed_group_by_fields()`
- `_is_field_visible_for_group_by()`
- `get_group_by_field()`

Priority:

1. saved `KanbanGroupBy` value for current user/model/app with `view_type="kanban"`;
2. class fallback `group_by_field`;
3. first allowed visible field.

Never returns a hidden field.

Result is cached on the request instance as **`_group_by_field_cache`** so `get_context_data` / load-more do not re-query `KanbanGroupBy` repeatedly.

---

## Board context (`get_context_data`)

Main responsibilities:

- validate group field type (Choice/FK only),
- build grouped columns + paginated cards,
- prepare display fields for cards from filtered columns,
- add per-card flags for drag permission.

### Column metadata

Always includes:

- `group_by_field`, `group_by_label`
- `allow_column_reorder` (FK with related `order`, and the user has `change_<related model>`; the drag handles are hidden otherwise)
- `class_name`, `kanban_attrs`, `height_kanban`
- `app_label`, `apps_label`, `model_name`

### Grouping behavior

- **Choice fields**: columns follow declared choice order; unknown DB values become `Unknown (...)` columns.
- **ForeignKey fields**:
  - column order by related model `order` when present else `pk`,
  - related records are limited to the active company when "all companies" is off and the related model has a `company` field (so grouping by a user field such as the lead owner lists only that company's users),
  - when the related model has more than `MAX_EMPTY_COLUMNS_RELATED` records and the field is not in `group_expand_fields`, only records that have cards get a column,
  - nullable FK can include `"None"` column,
  - optional related `color` field is used for column color; default hex `#f39022` maps to `"primary-600"`,
  - **bulk counts**: one `GROUP BY` / annotate over the filtered queryset (plus a null count when needed) instead of a `COUNT(*)` per column,
  - each column dict includes **`related_obj`**: the already-loaded related-model instance for that column (`None` for the null column).

### `related_obj` (generic contract)

Generics stay domain-agnostic. For FK grouping, each entry in `grouped_items` / `paginated_groups` carries:

| Key | Meaning |
|-----|---------|
| `related_obj` | Related stage/status (or other FK) instance for that column, or `None` |

Subclasses (e.g. CRM leads) may read attributes on `related_obj` **without re-querying**. Domain concepts such as a lead stage's `stage_type` belong only in lead/opportunity subclasses — not in `HorillaKanbanView`.

### Pagination without per-column `COUNT`

`_page_for_column(ordered_items, total_count, page_key)` builds a `Paginator` page and sets **`paginator.count = total_count`** from the bulk map, so Django does not issue another `COUNT(*)` per column.

### Card display fields

`filtered_columns = self._get_columns()` (already field-permission filtered by list base).

For each card:

- `item.can_drag` set by `can_user_modify_item`.
- `item.display_columns` built excluding the current group field.
- Supports:
  - direct field values,
  - `get_<field>_display()` for choice fields,
  - explicit method names already in `get_*_display` form.
- Missing values rendered as `"N/A"`.

---

## Column "load more" (`load_more_items`)

Used by helper route:

- `horilla_generics:kanban_load_more`
- URL pattern: `kanban-load-more/<str:app_label>/<str:model_name>/`

GET params:

- `column_key` (choice value, FK pk, or `"None"`)
- `page`

Flow:

1. Resolve group field and normalize `column_key`.
2. Reuse `get_queryset()` to preserve search/filter logic.
3. Filter only the requested column, order by `get_kanban_order_by()`.
4. Paginate and render `partials/kanban_items.html`.

Returns empty body when no further pages, and 400/500 on errors.

---

## Related routes and templates

Routes in `horilla_generics/urls.py`:

- `update-kanban-item/<app_label>/<model_name>/` -> `update_kanban_item`
- `update-kanban-column-order/<app_label>/<model_name>/` -> `update_kanban_column_order`
- `kanban-load-more/<app_label>/<model_name>/` -> helper view delegating to `load_more_items`
- `create-kanban-group/` -> kanban/group-by settings form (`HorillaKanbanGroupByView`)

Templates:

- `kanban_view.html`
- `partials/kanban_blocks.html`
- `partials/kanban_items.html`
- `kanban_settings_form.html`

---

## Real subclass example (`LeadKanbanView`)

```python
class LeadKanbanView(LoginRequiredMixin, HorillaKanbanView):
    model = Lead
    view_id = "Lead_Kanban"
    group_expand_fields = ("lead_status",)
    filterset_class = LeadFilter
    search_url = reverse_lazy("leads:leads_list")
    main_url = reverse_lazy("leads:leads_view")
    group_by_field = "lead_status"
    columns = ["title", "first_name", "email", "lead_source", "industry"]
    actions = LeadListView.actions
```

`get_context_data` reads `related_obj.stage_type` (CRM-only) when grouped by `lead_status`:

- the `won` stage (Converted) is removed from `grouped_items` and added to `link_columns` as a read-only column with a count, a message and a link to the Converted Lead list,
- a `lost` column gets `drop_url`, `drop_target` and `drop_open` so a drop opens the Lost Reason form.

`kanban_blocks.html` renders `link_columns`, and a column (or link column) that carries `data-drop-url` makes `global.js` open that URL (with `__id__` replaced by the card id) instead of moving the card; the card stays in place until the dialog is saved. See [lead stages](../../../../horilla_crm/leads/lead_stages.md#kanban--detail-pipeline).

Route example:

```python
path("leads-kanban/", views.LeadKanbanView.as_view(), name="leads_kanban")
```

See also [lead stages](../../../../horilla_crm/leads/lead_stages.md#kanban--detail-pipeline).

---

## Grouping by a field that isn't a model column

The board never calls `Model._meta.get_field()` directly for the grouping field: `get_context_data`, `load_more_items`, `update_kanban_item` and `update_kanban_column_order` call `self.get_group_field(group_by)` (see [list.md](list.md#extension-hooks-for-fields-that-arent-model-columns)). A Choice-style field returned by an override gets the same column handling as a `choices` model field, and after a card move `item.save()` is followed by `persist_group_value(item, group_by)` so the new value can be stored outside the model table.

`_get_allowed_group_by_fields()` is the place to add such a field to the settings dropdown, and the settings form (`KanbanGroupBy.save()` accepts only real fields) needs its own handling in the extension that supplies the field.

`_inherit_kanban` cannot target the shared `HorillaKanbanView` base, so an extension that applies to every board registers one `KanbanExtension` per concrete kanban view (from a pre-compose hook, once all views are imported).

---

## Notes

- `kanban_order_by` accepts a string or tuple/list; useful for stable secondary ordering.
- Item updates and column reordering do not rebuild the board; they return a message that is swapped into `#messages-container`.
- Group-by preferences are shared infrastructure with GroupBy view but separated by `view_type` (`kanban` vs `group_by`).
- Do **not** bake CRM fields like `stage_type` into `HorillaKanbanView`; attach **`related_obj`** and let product subclasses decide.
