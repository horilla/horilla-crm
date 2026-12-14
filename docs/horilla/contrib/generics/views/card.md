# Horilla Card View (`horilla_generics/views/card.py`)

## 🎯 Purpose

`HorillaCardView` is a **ListView-like** view that renders list data as a **grid of cards** (tiles).

It reuses `HorillaListView` queryset/filter/search/action behavior, but switches:
- template from the list/table layout to the card layout (`card_view.html`)
- HTMX “load more” behavior to load additional cards via a partial (`partials/card_view_load_more.html`)

---

## 📦 Module location

```text
horilla_generics/views/
└── card.py
horilla_generics/templates/
├── card_view.html
└── partials/
    ├── card_view_cards.html
    └── card_view_load_more.html
```

---

## 🔁 Main class: `HorillaCardView`

### 📍 Definition (summary)

```python
class HorillaCardView(HorillaListView):
    template_name = "card_view.html"
    paginate_by = 24
    bulk_select_option = False
    table_class = False
    table_width = False
    show_subtitle = True   # False: only the title, the detail rows start at the 2nd column
    show_avatar = False    # True: show the initials circle on each card
```

### 🎯 What it changes vs `HorillaListView`

- Uses `template_name = "card_view.html"` for normal requests.
- Uses `render_to_response()` override to support:
  - full card page renders
  - HTMX infinite-scroll “load more” via partials
- Sets card-specific defaults:
  - `paginate_by = 24` (how many cards per page)
  - disables bulk/table styling flags (`bulk_select_option=False`, `table_class=False`, `table_width=False`)
- A card opens its record when clicked anywhere (`partials/card_view_cards.html`), using the `hx-get` attributes of the title column's `col_attrs`. Clicks on links, buttons, inputs and the card menu are ignored. A `row_click` key set to `False` in `col_attrs` turns this off; the key is never rendered onto the element.

---

## Card layout (`partials/card_view_cards.html`)

A card has a bold **title** (the first column), an optional grey **subtitle** (the second column) and then one **detail row** per remaining column. The layout was made compact so more records fit on the screen and every column of the card is rendered in the same way as on the kanban cards (see [kanban.md](kanban.md#card-layout)).

### Options

| Attribute | Default | Effect |
|-----------|---------|--------|
| `show_subtitle` | `True` | `False` for cards that have no subtitle: only the title is shown and the detail rows start at the 2nd column. The Lead card sets it to `False`. |
| `show_avatar` | `False` | `True` shows an initials circle (`w-8 h-8`) before the title. |

`HorillaCardView.get_context_data` adds `show_avatar` and `show_subtitle` to the list context. The card view no longer shows the initials circle by default.

### Field icons

A model can declare an icon for each field next to `CURRENCY_FIELDS`:

```python
class Lead(...):
    FIELD_ICONS = {
        "email": "fa-envelope",
        "contact_number": "fa-phone",
        "annual_revenue": "fa-money-bill-wave",
    }
```

A detail row shows the icon in a soft circle (`w-5 h-5 rounded-full bg-primary-300 text-primary-600`, glyph `text-[9px]`) instead of the "Label:" text; a field with no declared icon keeps its label. The template gets the icon with the `field_icon` filter (`data|field_icon:cell.1`), which calls `get_field_icon(model, field_name)` ([methods.md](../methods.md#get_field_icon)). Hovering the title, the subtitle or a row shows `Label: full value` in a `title` tooltip. Values longer than 20 characters are cut with `truncatechars:20`.

### Compact spacing

Card padding is `px-3 py-2` (was 20px on every side), the card has no bottom margin (the grid already has a gap), `card_view.html` uses `gap-3 p-3` for the grid (was 4), the header has no bottom padding and `mb-2`, text lines use `mb-0.5` with a tight line height, and the title column gets `pe-6` when the card has actions so a long title does not run under the three-dot menu. The menu button sits at the card's top-right corner (`.card-item-menu-btn` in `static/assets/css/style.css`: `top: 0.375rem; right: 0.25rem`; mirrored to the left in `rtl.css`) and its dropdown is wider with larger text.

### Open menu above the next card

Each card lifts on hover (`hover:-translate-y-1`), which gives it its own stacking layer, so the card below used to be painted over the end of the open menu and the last action (for example Delete) could not be clicked. The card now carries `hover:z-20 focus-within:z-20`, and `.card-item-menu` has `z-index: 50` with a white background and shadow in `style.css`.

### No columns

`partials/card_view_cards.html` (and `partials/list_view_rows.html`) wrap the row loop in `{% if columns %}`: a view with no visible columns renders no cards instead of failing on the first column. See [field_selector.md](helpers/field_selector.md).

---

## ⚙️ `render_to_response()` behavior

### 📍 Function signature

```python
def render_to_response(self, context, **response_kwargs):
    ...
```

### ✅ Step-by-step behavior

1. Detect HTMX:
   - `is_htmx = self.request.headers.get("HX-Request") == "true"`
2. Add/override:
   - `context["request_params"] = self.request.GET.copy()`
3. If HTMX:
   - `page_kwarg = getattr(self, "page_kwarg", "page")`
   - if `self.request.GET.get(page_kwarg)` is present:
     - render `partials/card_view_load_more.html` via `render_to_string(...)`
     - return `HttpResponse(html)`
   - else:
     - render full template via `render(self.request, "card_view.html", context)`
4. If not HTMX:
   - delegates to `super(HorillaListView, self).render_to_response(...)`

---

## 🎨 Templates and required context

Card rendering is split into:
- `card_view.html` (page wrapper + “no records” UI)
- `partials/card_view_cards.html` (renders each card + HTMX sentinel)
- `partials/card_view_load_more.html` (wraps `card_view_cards.html` for HTMX load-more)

Below are the context variables used directly in these templates.

---

## 📍 `card_view.html` context variables (with examples)

### Wrapper & reload

| Context variable | Where used | Example value |
|---|---|---|
| `view_id` | wrapper div id: `id="{{ view_id|safe }}"` and hx-target | `"leads-card-view"` |
| `filter_reload_url` | `data-filter-reload-url` if provided | `"/leads/lead-view/?status=open&view_type=all"` |
| (fallback) `request.path` | used when `filter_reload_url` is missing | `"/leads/leads_view/"` |
| `request` | many template accesses: `request.GET.urlencode`, `request.path` | Django request object |

### Filtering/UI includes

| Context variable | Where used | Example value |
|---|---|---|
| `filter_set_class` | `{% if filter_set_class %}{% include "filterpanel.html" %}` | `LeadFilter` (a FilterSet class) or `None` |
| `enable_quick_filters` | includes quick filters bar | `True` |

### Data / empty state

| Context variable | Where used | Example value |
|---|---|---|
| `queryset` | `{% if queryset %}` + card rendering block | `QuerySet[Lead]` |
| `no_record_section` | controls whether “empty section” spacer is shown | `True` |
| `view_type` | saved_list block + empty-message behavior | `"all"` or `"saved_list_12"` |
| `model_verbose_name` | empty-message text | `"Leads"` |
| `no_record_msg` | overrides empty message when set | `"No leads found for the selected filters."` |
| `no_found_img` | used as image path fallback | `"assets/img/not-found.svg"` (or empty to default) |

### Saved filter list empty-state controls

`HorillaListView` sets these keys when `view_type` starts with `saved_list_...`.

| Context variable | Where used | Example value |
|---|---|---|
| `saved_list_name` | shown in empty state text via `blocktrans with view=saved_list_name` | `"My Public Filters"` |
| `saved_list_is_owner` | decides whether to show “Delete List” button | `True` |

### “Add new” button (empty state)

`HorillaListView` provides `no_record_add_button`.

| Context variable | Where used | Example value |
|---|---|---|
| `no_record_add_button` | button hx-get attrs | `{ "url": "/leads/create/?new=true", "target": "#modalBox", "swap": "innerHTML", "onclick": "openModal()", "class": "...", "attrs": '...' , "title": "Add New" }` |

### URL used for delete saved list

| Context variable | Where used | Example value |
|---|---|---|
| `main_url` | `hx-vals` for delete list modal | `"/leads/leads_view/"` |

---

## 📍 `partials/card_view_cards.html` context variables (with examples)

This partial iterates cards and renders a **pagination sentinel** for HTMX.

| Context variable | Where used | Example value |
|---|---|---|
| `queryset` | `{% for data in queryset %}` | `QuerySet[Lead]` |
| `columns` | used to decide what fields display per card | `[("Title","title"), ("Status","status"), ...]` |
| `col_attrs` | maps `field_key -> attrs` (permissions, hx-get, etc.) | `[{ "title": { "hx-get": "…", "permission": "leads.view_lead", ... } }]` (format depends on your list view column attrs generation) |
| `visible_actions` | dropdown actions per card | `[{ "action": "Edit", "attrs": 'hx-get="..."', ... }, ...]` |
| `view_id` | hx-select/hx-target selectors + sentinel list | `"leads-card-view"` |
| `has_next` | sentinel render toggle | `True` |
| `next_page` | used for sentinel hx-get page number | `3` |
| `search_params` | appended to hx-get query string | `"status=open&field=title&operator=icontains"` |
| `request` | `request.path` and theme/color access | Django request object with `active_company` |

### Request-dependent fields (via `request.active_company`)

The partial uses:
- `request.active_company.companytheme_set.first.theme.primary_400`
- `request.active_company.companytheme_set.first.theme.primary_600`

Example:
- `primary_400 = "#F7C8C1"`
- `primary_600 = "#E54F38"`

If missing, the template falls back to:
- `#F7C8C1` / `#E54F38` via `|default`.

---

## 📍 `partials/card_view_load_more.html` context variables

It just wraps `card_view_cards.html` and therefore needs:
- `view_id`
- all variables required by `card_view_cards.html` (`queryset`, `columns`, `col_attrs`, `visible_actions`, `has_next`, etc.)

`HorillaCardView.render_to_response()` calls:
- `render_to_string("partials/card_view_load_more.html", context, request=self.request)`

So `request` is explicitly passed to the template rendering call.

---

## 🧪 Usage example (subclass like other Navbar/List views)

Your app usually subclasses `HorillaCardView` through a list view or replaces only `template_name`/pagination via inheritance.

Example skeleton:

```python
from horilla.urls import reverse_lazy
from horilla_generics.views.card import HorillaCardView
from horilla_crm.leads.models import Lead
from horilla_crm.leads.filters import LeadFilter


class LeadCardView(HorillaCardView):
    model = Lead
    view_id = "leads-card-view"

    search_url = reverse_lazy("leads:leads_list")
    main_url = reverse_lazy("leads:leads_view")
    filterset_class = LeadFilter

    enable_quick_filters = True
    enable_actions = True

    # Used by empty state
    no_record_section = True
    no_record_msg = "No leads match your filters."

    # Used by empty state "Add New" button
    no_record_add_button = {
        "url": f"{reverse_lazy('leads:leads_create')}?new=true",
        "target": "#modalBox",
        "swap": "innerHTML",
        "onclick": "openModal()",
        "class": "bg-primary-600 rounded-md hover:bg-primary-800 transition duration-300 text-white text-sm px-4 py-2 m-auto flex",
        "attrs": "",
        "title": "Add New",
    }
```

Once you route this view and load it in your pages:
- HTMX requests with `HX-Request: true` and a `page` query param will load more cards via `card_view_load_more.html`.
- Normal GET requests render `card_view.html`.

---

## 📌 Summary

- Use `HorillaCardView` to render `HorillaListView` data as cards.
- `card_view.html` + `partials/card_view_cards.html` define the required template context.
- The view sets:
  - `template_name = "card_view.html"`
  - `paginate_by = 24`
  - HTMX “load more” partial rendering when a page query param is present.



---

## Changes in v1.20.0 (week of 2026-12-07)

- Compact cards (`b1cc711ef`): smaller padding, grid gap, avatar and line spacing; title keeps clear of the menu.
- Field icons from `FIELD_ICONS`, bold title, optional subtitle (`show_subtitle`) and avatar (`show_avatar`), tooltips with `Label: value`.
- Open card menu is drawn above the next card (`hover:z-20 focus-within:z-20`).
- Rows render only when the view has columns.
