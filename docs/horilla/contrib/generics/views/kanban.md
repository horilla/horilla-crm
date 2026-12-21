# Kanban view (`horilla/contrib/generics/views/kanban.py`)

## Purpose

`HorillaKanbanView` is the generic HTMX kanban board view built on top of `HorillaListView`.

It provides:

- grouping into columns by a selected field (Choice or ForeignKey),
- per-user persisted group-by preference via `KanbanPreference.field_name`,
- per-user choice of the fields shown on the cards (`KanbanPreference.card_fields`, one selection per kanban view class),
- field icons on cards (`FIELD_ICONS` declared on the model),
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
| `height_kanban` | `None` | Optional board height class/style passed to template. The special value `"fit"` makes each column fill the window from its top edge down (see [Fitted height](#fitted-height-height_kanban--fit)). |
| `show_subtitle` | `True` | `False` for cards with no subtitle: only the title is shown and the icon rows start at the 2nd column. |
| `show_avatar` | `False` | `True` shows the profile photo (`item.profile`) or the initials of the title on each card (the user kanban). |
| `list_column_visibility` | `False` | Kanban cards no longer read the per-user saved **list** columns; they use the view's own `columns` (or the user's saved card fields). A change to a view's default columns reaches everyone. |
| `exclude_kanban_fields` / `include_kanban_fields` | `""` / `None` | Limit the fields offered by "Kanban Group By". |
| `exclude_kanban_card_fields` (optional) | not set | Names hidden from the "Kanban Card Fields" picker (read with `getattr`; no view in the repository sets it). `exclude_columns` also hides fields there. |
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

Malformed requests (v1.21.0) no longer return a 500; each shows an error message and reloads the board through a `ScriptResponse`: a non-numeric `item_id` or `new_column` in `update_kanban_item`, an `app_label` / `model_name` that is not a model, a `column_order` that is not valid JSON or not a list, and a non-numeric id inside it. A column order holding an id that is not a stage is rejected as a whole and rolled back. The empty column (`EMPTY_COLUMN_KEY`) and the link columns (keys starting with `LINK_COLUMN_PREFIX`, `"link-"`) the board sends along are skipped in that check. Unexpected errors while saving the order are logged with a traceback.

---

## Group-by field selection

Same pattern as group-by view, but scoped to kanban settings:

- `_get_kanban_exclude_include_fields()`
- `_get_allowed_group_by_fields()` (uses `KanbanPreference.get_model_groupby_fields`, from `GroupByFieldsMixin`)
- `_is_field_visible_for_group_by()`
- `get_group_by_field()`

Priority:

1. saved `KanbanPreference.field_name` for current user/model/app (a blank value, as left by the card field picker, counts as nothing saved);
2. class fallback `group_by_field`;
3. first allowed visible field.

Never returns a hidden field.

Result is cached on the request instance as **`_group_by_field_cache`** so `get_context_data` / load-more do not re-query `KanbanPreference` repeatedly.

The `view_type` column of the old `KanbanGroupBy` table is gone: the Group By page has its own `GroupByPreference` table (see [groupby.md](groupby.md)).

---

## Card fields (`_get_columns`, `_card_value`)

Cards used to show the view's fixed `columns`. Now a user can pick them (**Kanban Card Fields** in the gear menu, `KanbanCardFieldSelectorView`, see [field_selector.md](helpers/field_selector.md#kanbancardfieldselectorview)).

`HorillaKanbanView._get_columns()`:

1. reads the user's `KanbanPreference` row for the model (`model_name=self.model.__name__`);
2. takes `card_fields[self.__class__.__name__]`, a list of `[verbose_name, field_name]` pairs (the dict has one entry per kanban view class, so each tab of the Activities page has its own; a composed extension class is stored under its own name, `<Target>Extended`);
3. when there is no usable selection, returns `super()._get_columns()` (the view's `columns`);
4. otherwise drops fields the user may not see (`filter_hidden_fields`) and returns the rest in the saved order.

`_card_value(value)` formats the text on a card: `None` -> `"–"`; otherwise `format_datetime_value(value, user=..., company=get_active_company(request))` (from `templatetags/horilla_tags/_shared.py`), so dates and times use the user's formats, falling back to `str(value)`.

Both card builders (`get_context_data` and `load_more_items`) now add `"icon": get_field_icon(self.model, field_name)` and `"value": self._card_value(value)` to every entry of `item.display_columns`, and add `show_avatar` and `show_subtitle` to the context.

The kanban picker allows at most 5 body fields after the header (and sub title). The first column is the title, the second the subtitle (unless `show_subtitle` is `False`), the rest are icon rows.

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

`filtered_columns = self._get_columns()` (the user's saved card fields for this view class, else the view's `columns`; field-permission filtered).

For each card:

- `item.can_drag` set by `can_user_modify_item`.
- `item.display_columns` built excluding the current group field; each entry is `{"name", "label", "icon", "value"}`.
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
- `create-kanban-group/` -> kanban/group-by settings form (`HorillaKanbanGroupByView`, menu name **Kanban Group By**)

Templates:

- `kanban_view.html`
- `partials/kanban_blocks.html`
- `partials/kanban_items.html`
- `kanban_settings_form.html`
- `field_selector_modal.html` (the Kanban Card Fields picker)

Other routes used by the board: `kanban-card-field-selector/` (`generics:kanban_card_field_selector`, card fields) and `group-by-preference/` (Group By page, not the kanban).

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
    show_subtitle = False
    columns = ["title", "email", "contact_number", "annual_revenue"]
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

`_get_allowed_group_by_fields()` is the place to add such a field to the settings dropdown, and the settings form (`GroupByFieldsMixin.save()` accepts only real fields) needs its own handling in the extension that supplies the field.

`_inherit_kanban` cannot target the shared `HorillaKanbanView` base, so an extension that applies to every board registers one `KanbanExtension` per concrete kanban view (from a pre-compose hook, once all views are imported).

---

## Card layout

`partials/kanban_items.html` (and `partials/card_view_cards.html` for the card view) draw each card:

- **Title**: the first column, bold (`text-sm font-semibold text-gray-900`), a `card-open-title` link when `kanban_attrs` carry `hx-*` attributes.
- **Subtitle**: the second column, small grey text, only when `show_subtitle` is true and the card has more than one column.
- **Icon rows**: `item.display_columns|detail_columns:show_subtitle`. A column that has an `icon` shows it in a soft circle (`w-5 h-5 rounded-full bg-primary-300 text-primary-600`, glyph `text-[9px]`); a column without a declared icon keeps its `Label:` text. Rows truncate with ellipsis.
- **Tooltips**: the title, subtitle and each row have `title="Label: value"` with the full value.
- **Avatar** (`show_avatar`): a `w-8 h-8` circle with `item.profile.url` or the initials of the title.
- **Compact**: card padding `px-3 py-2`, header `mb-2`, row spacing `mb-0.5`, title column `pe-6` when the card has actions so it does not run under the menu.

Cards per module (title plus three rows):

| Kanban | Title | Rows |
|--------|-------|------|
| Lead | title | email, phone, annual revenue |
| Account | name | phone, industry, annual revenue |
| Contact | full name (`get_full_name`) | account (`get_account_name`, first linked account), email, phone |
| Campaign | campaign name | type, start date, expected revenue |
| Opportunity | name | account, amount, close date |
| Task | subject | related record, priority, due date |
| Meeting | subject | related record, start date, host |
| Call | subject | related record, call type, call duration |
| Event | subject | related record, start date, location |
| User | full name | email, phone, city (role is the subtitle; `show_avatar = True`) |

The Lead, Account, Contact, Campaign, Opportunity and per-type activity kanbans (and the Lead, Account, Campaign and Opportunity card views) set `show_subtitle = False`, so their first column is the title and the next three columns are the icon rows.

### Field icons (`FIELD_ICONS`)

Each model with a kanban view declares an icon per field:

```python
class Account(...):
    CURRENCY_FIELDS = ["annual_revenue"]
    FIELD_ICONS = {"account_number": "fa-hashtag", "industry": "fa-industry"}   # name -> Font Awesome class
```

See [methods.md](../methods.md#get_field_icon). A field with no icon keeps its text label.

### Open menu above the next card

The three-dot menu is drawn inside the card and is taller than it, and a hovered card has its own stacking layer (`hover:-translate-y-1`), so the next card used to paint over the last action (Delete on the Leads board). The card wrapper is now `relative ... hover:z-20 focus-within:z-20` and `.card-item-menu` has `z-index: 50` with a white background (`static/assets/css/style.css`). The button sits at the card's top-right corner (`top: 0.375rem; right: 0.25rem`, mirrored in `rtl.css`), the dropdown is wider with larger text.

### Column header

`kanban_blocks.html` wraps the column header in `sticky top-0 z-10 bg-white` so cards scrolling under the header no longer show through the translucent `bg-surface`; the inner header keeps `bg-surface`.

### Fitted height (`height_kanban = "fit"`)

With `height_kanban = "fit"` the column gets the class `kanban-fit` instead of a height class, and `kanban_view.html` adds a script that sets each `.kanban-block.kanban-fit` height to `window.innerHeight - block top - 32` (minimum 250px) on load, on `resize` and after every `htmx:afterSettle` (bound once with `window.__kanbanFitBound`). The user kanban uses it.

### Folding columns (`toggleKanbanFold`)

Open columns share the free width of the board: `flex-1 basis-[250px] min-w-[250px] max-w-[450px]`, so they widen when a neighbour is folded (up to 450px, never under 250px). A folded column is a 56px strip. The fold styling is Tailwind classes on the column (`[&.kanban-folded]:...`) and its parts (`group-[.kanban-folded]/kanban:...` on header, title, count, button, icons and cards area); the plain class names `kanban-block`, `kanban-folded`, `kanban-fold-btn`, `kanban-fold-icon` stay because `global.js` toggles and finds them. The old fold block in `style.css` (with `!important` widths that would have defeated the animation) was removed. Both normal columns and link columns carry the same classes.

`toggleKanbanFold(ev, btn)` measures every column before and after the toggle (FLIP) and animates each one from its old box to its new one for `KANBAN_FOLD_DURATION_MS = 500` ms with `ease`; the folded column also animates its width. The animation is skipped under `prefers-reduced-motion: reduce`. The folded keys are stored by `getKanbanFolded()`; a column that was folded in the saved state is folded straight away on load (`applyKanbanFold`).

---

## Notes

- `kanban_order_by` accepts a string or tuple/list; useful for stable secondary ordering.
- Item updates and column reordering do not rebuild the board; they return a message that is swapped into `#messages-container`.
- Group-by preferences live in `KanbanPreference` (kanban) and `GroupByPreference` (Group By page), two tables sharing `GroupByFieldsMixin`.
- Do **not** bake CRM fields like `stage_type` into `HorillaKanbanView`; attach **`related_obj`** and let product subclasses decide.


---

## Changes in v1.20.0 (week of 2026-12-07)

- Users choose the fields on the cards (**Kanban Card Fields**, up to 5 body fields) and the choice is saved per kanban view class in `KanbanPreference.card_fields`.
- `KanbanGroupBy` was renamed `KanbanPreference` (no `view_type`); the gear action "Kanban Settings" is now **Kanban Group By**.
- Cards show a field icon from the model's `FIELD_ICONS`, a bold title and three detail rows; `show_subtitle`, `show_avatar` and `height_kanban = "fit"` added; kanban views no longer read the saved list columns.
- Compact cards, opaque sticky column header, menu in the card corner, open menu above the next card.
- Open columns use the width a folded column frees and the fold is animated (500 ms).
- Dates and times on cards use the user's formats (`_card_value`).
