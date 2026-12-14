# Horilla Generics app — deep dive (`horilla.contrib.generics`)

The **generics** app is the Horilla platform’s **class-based view (CBV) framework**: list/kanban/card/detail/timeline/chart views, filter panels, single/multi-step forms, Select2 endpoints, and template tags that glue HTMX + Tailwind + permission checks.

---

## App startup (`apps.py`)

`GenericsConfig`:

| Setting | Value |
|---------|--------|
| `name` | `horilla.contrib.generics` |
| `label` | `generics` |
| `url_prefix` | `generics/` |
| `url_namespace` | `generics` |
| `auto_import_modules` | **`signals`** only |

There is **no `menu.py`** here—generics is infrastructure, not a user-facing module in the sidebar.

Signals typically wire universal behaviors (audit helpers, cache invalidation—read `signals.py`).

---

## Architectural layers

### Views (`horilla.contrib.generics.views`)

| Layer | Responsibility |
|-------|----------------|
| `HorillaView` | Base shell integration; use with [settings list shell](../core/settings_list_shell.md) (`settings_list_shell.html` or `my_settings_list_shell.html`) for Settings list pages. |
| `HorillaListView`, `HorillaKanbanView`, `HorillaCardView` | Data tables, boards, card grids with export + bulk actions. |
| `HorillaDetailView`, `HorillaDetailTabView`, `HorillaSplitView` | Record detail, tabs, master/detail panes. |
| `HorillaSingleFormView`, `HorillaMultiStepFormView` | Create/update flows; targeted by **duplicates** `inject.py`. |
| `HorillaChartView`, `HorillaTimelineView`, `HorillaGroupByView` | Analytics visualizations. |
| `HorillaFieldSelectionView` | Shared "Insert Fields" modal for mail and notification templates. |
| `helpers/*` | Column builders, edit-field widgets, filter list, Select2, timeline settings. |
| `toolkit/*` | Bulk delete/update/export, form mixin builders. |

Entry index: [views/views_init.md](views/views_init.md).

### Forms (`horilla.contrib.generics.forms`)

- `HorillaModelForm`, `HorillaMultiStepForm`, condition fields, field-permission mixin.
- `HorillaModelForm.get_fieldsets()` for template-driven fieldset rendering (extensions use `fieldsets_insert`).
- Start here: [forms/forms_init.md](forms/forms_init.md).

### Formatting (`horilla.contrib.generics.formatting`)

- `DateTimeFormatter` — Gregorian **format and parse**; composed via [`_inherit_formatter`](../../extension/formatting/inherit.md).
- Details: [formatting/datetime.md](formatting/datetime.md).

### Filters

- `HorillaFilterSet` + `OwnerFiltersetMixin` patterns: [filters.md](filters.md).

### Template tags (`templatetags/horilla_tags`)

- Actions, permissions, navigation, assets, dates, history: [templatetags/horilla_tags/horilla_tag_init.md](templatetags/horilla_tags/horilla_tag_init.md).

### Record history sources (`history.py`)

Opt-in helpers that let a record list another record's activities, notes and emails (`get_history_sources()`) and declare itself read-only (`is_record_locked`). Used by the Notes & Attachments tab (`history_q`, `guard_foreign_row_action`, `history_source_pill`) and the detail/edit-field permission checks.

### Methods (`methods.py`)

- Server-side helpers shared across views (pagination, export, HTMX fragment selection).
- `get_field_icon(model, field_name)`: the icon a model declares in `FIELD_ICONS` for kanban and card cards (see [methods.md](methods.md#get_field_icon)).

---

## URL surface

`generics/` routes expose:

- Generic CRUD/list endpoints used when apps reuse stock patterns.
- **Select2** JSON endpoints under paths like `/generics/{app}/{model}/select2/` (see `views/helpers/select2.md`).

The per-user view setting endpoints are:

| Name | Path | What it does |
|------|------|--------------|
| `column_selector`, `reset_columns_to_default` | `column-selector/`, `reset-columns-to-default/` | **List Fields** picker and its reset |
| `detail_field_selector`, `save_detail_fields`, `reset_detail_fields` | `detail-field-selector/`, `save-detail-fields/`, `reset-detail-fields/` | detail view field picker, save, reset |
| `split_column_selector` | `split-column-selector/` | **Split View Fields** picker |
| `kanban_card_field_selector` | `kanban-card-field-selector/` | **Kanban Card Fields** picker |
| `create_kanban_group` | `create-kanban-group/` | **Kanban Group By** form |
| `group_by_preference_save` | `group-by-preference/<app_label>/<model_name>/` | saves the Group By page selectors |

All pickers run on one `FieldSelectorView` ([views/helpers/field_selector.md](views/helpers/field_selector.md)); the settings live in per-user tables that inherit `UserViewPreference` (`ListColumnVisibility`, `DetailFieldVisibility`, `SplitViewFieldVisibility`, `KanbanPreference`, `GroupByPreference`).

Reverse names always use namespace **`generics:`**—confirm exact names in `horilla/contrib/generics/urls.py`.

---

## Extension resolution (`horilla.extension`)

List, detail, navbar, card, kanban, form, formatter, and view layers resolve **composed subclasses** at runtime when extension apps register `_inherit_*` specs:

| View / form | Resolution |
|-------------|------------|
| `HorillaListView.as_view()` | `resolve_list_view_class()` / `resolve_filterset_class()` |
| `HorillaDetailView.as_view()` | `resolve_detail_view_class()` |
| `HorillaNavView.as_view()` | `resolve_nav_view_class()` |
| `HorillaSingleFormView` / `HorillaMultiStepFormView` | `resolve_form_class()` in `get_form_class()` |
| `horilla.views.generic.FormView` | `resolve_form_class()` in `get_form_class()` ([generic.md](../../views/generic.md)) |
| `horilla.views.generic.View.as_view()` | `resolve_view_class()` ([view inherit](../../extension/view/inherit.md)) |
| Template date/time + list/bulk date parse | `get_datetime_formatter()` → composed `DateTimeFormatter` |

Target apps register URLs in `AppLauncher.ready()` before extension apps import `lists.py` / `details.py` / `navbars.py`; `bootstrap_extensions()` in `horilla/urls/project.py` composes all layers after `apps.ready`. See [../../extension/inherit.md](../../extension/inherit.md).

Platform code comments and tests use **core** examples (`UserFilter`, `UserFormSingle`, `UserListView`); CRM modules use the same APIs with `horilla_crm.*` targets.

---

## Cross-app integration via `_inherit_view`

Other apps extend generics declaratively, through `ViewExtension` (`_inherit_view`) targeting shared base classes — not by patching them at import time:

- **`horilla.contrib.duplicates.view_extensions`** — `DuplicateCheckSingleFormExtension`/`DuplicateCheckMultiStepFormExtension` extend `form_valid` on `HorillaSingleFormView`/`HorillaMultiStepFormView`; `DuplicateTabExtension` extends `_prepare_detail_tabs` on `HorillaDetailTabView`; `DuplicateCheckBulkEditExtension` extends `UpdateAllFieldsView.check_before_save` (bulk Edit Details).
- **`horilla.contrib.cadences.view_extensions`** — `CadenceTabExtension` extends `_prepare_detail_tabs` on `HorillaDetailTabView` to add the Cadence tab when applicable.

A registration on a shared base class (`HorillaSingleFormView`, `HorillaMultiStepFormView`, `HorillaDetailTabView`) applies to every concrete subclass automatically — `resolve_view_class()` checks an exact match for the concrete class first, then falls back to checking each base class in its MRO. See `docs/horilla/extension/inherit.md`'s "Targeting a shared base class".

When debugging odd form/tab behavior, inspect `horilla.extension.view.registry.VIEW_EXTENSION_REGISTRY` for what's registered against a given target, or use `resolve_view_class()`'s debug helpers.

---

## How to build a new screen (checklist)

1. Subclass the narrowest Horilla view (`HorillaListView`, …).
2. Set `model`, `filterset_class`, `form_class`, `template_name` (or rely on conventions).
3. Register URL under **your** app’s `urls.py` with `LoginRequiredMixin`.
4. Register model for features + permissions in **your** app’s `registration.py`.
5. Add menu item pointing at your named URL with `MAIN_CONTENT_HX_ATTRS` when embedding in shell.

---

## Documentation map (existing deep files)

- List / detail / kanban / chart / timeline: [views/](views/list.md)
- Toolkit (bulk ops): [views/toolkit/toolkit_init.md](views/toolkit/toolkit_init.md)
- Forms: [forms/](forms/generics.md)
- Date/time formatter: [formatting/datetime.md](formatting/datetime.md)
- Filters: [filters.md](filters.md)
- Field pickers and per-user view settings: [views/helpers/field_selector.md](views/helpers/field_selector.md)

---

## Related documentation

- Core permissions & models: [../core/core_app.md](../core/core_app.md)
- Duplicates integration: [../duplicates/duplicates.md](../duplicates/duplicates.md)


---

## Changes in v1.20.0 (week of 2026-12-07)

- One shared field picker (`FieldSelectorView`) for list, detail, split view and kanban card fields; user view settings moved into their own tables; kanban card fields and several group by fields are saved per user; "Not Equals" and many-to-many filters; kanban and card cards with field icons; checked uploads for notes and attachments; clearer bulk export failures. See each module's "Changes in v1.20.0" section.
