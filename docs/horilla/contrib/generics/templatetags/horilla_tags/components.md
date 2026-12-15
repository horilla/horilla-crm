# Component template tags (`horilla_generics/templatetags/horilla_tags/components.py`)

## Purpose

`components.py` is the shared markup for buttons, badges, breadcrumbs, the red error box, and HTMX anchors. Tags render templates under `horilla/contrib/generics/templates/components/`.

`horilla_tags` is a built-in library. Do not add `{% load horilla_tags %}`.

The rollout notes, including pills and buttons that are still pasted by hand, are in [Plan_INCLUSION_TAGS.md](../../../../../../plans&review/Plan_INCLUSION_TAGS.md).

---

## `HX_TAGS` and `html_attr_name`

A template keyword cannot contain a colon or a hyphen. `HX_TAGS` maps the keyword to the HTML attribute. `html_attr_name` reads that map. `{% reload_button %}`, `{% hx_anchor %}`, and `{% btn %}` all use it.

| Keyword | HTML attribute |
|---------|----------------|
| `hx_get`, `hx_post`, `hx_put`, `hx_patch`, `hx_delete` | the matching `hx-*` verb |
| `hx_target`, `hx_swap`, `hx_trigger`, `hx_select`, `hx_push_url`, `hx_indicator`, `hx_vals`, `hx_include`, `hx_sync` | the matching `hx-*` attribute |
| `hx_on_click` and `hx_on__click` | `hx-on:click` |
| `hx_on__after_request` | `hx-on::after-request` |

`__` stands in for a colon. An htmx lifecycle event keeps the second colon (`hx-on::after-request` runs on `htmx:afterRequest`). A name that is not in the map still turns underscores into hyphens, so `data_toggle` is `data-toggle`.

Add a DOM event to `HX_TAGS` before using it. `hx_on__keyup` is not listed, and the hyphen fallback would write `hx-on--keyup`, which htmx reads as `htmx:keyup`.

`True` is a bare attribute. `None`, `False`, and `""` leave the attribute off.

---

## `{% reload_button %}`

Renders `components/_reload_button.html`. The container selector is both `hx-target` and `hx-select`. The URL defaults to the current path plus the query string.

```django
{% reload_button "#mainContent" %}
{% reload_button "#report-content" url=report_detail_url %}
```

## `{% modal_header %}`

Renders `components/_modal_header.html`: title, optional count pill, close icon.

```django
{% modal_header _("Account Hierarchy") %}
{% modal_header _("Insert Fields") on_close="closeContentModal()" %}
```

## `{% spinner %}`

Renders `components/_spinner.html`. Sizes are `xs`, `sm`, `md`, and `lg` (the default). `centered=True` wraps the ring.

```django
{% spinner %}
{% spinner "sm" centered=True %}
```

## `{% error_box %}`

Renders `components/_error_box.html`. This is a new Horilla tag. The colour, shape and padding stay `bg-red-100 text-red-500 rounded px-3 py-2`; size only changes the text size and the margin. `size` is `xs` (the default) or `sm`. Any other size raises `ValueError`, the same way `{% spinner %}` rejects an unknown size.

| Size | Extra classes | Use |
|------|---------------|-----|
| `xs` | `text-xs mt-1` | A field error |
| `sm` | `text-sm mb-4` | A form or page error |

When a hand-written `bg-red-50 text-red-500` box is replaced by this tag, the size follows the text class already on that box. A box with `text-xs` takes no `size` argument, because `xs` is the default. A box with `text-sm` must pass `size="sm"`. The parameter name is `size`, not `sizing`.

`errors` is rendered in a loop with `<br>` between messages and none after the last. `None` and an empty list render no `<div>`, so the caller does not wrap the tag in `{% if %}`. A string, including a lazy translation (`gettext_lazy`), is one message. A Django `ErrorList` is the loop. A map such as `form.errors` is flattened into its messages, not its field names. Messages are escaped.

`extra_class` is appended after the size classes. `extra_attr` is one HTML attribute name. An empty `attr_value` writes that name as a boolean attribute (`data-field-error` with no `=`). The name and value are escaped in Python and passed to the template as one attribute, so the template never writes `{{ name }}="{{ value }}"`.

```django
{% error_box field.errors extra_attr="data-field-error" %}
{% error_box form.non_field_errors size="sm" extra_attr="data-form-error" %}
{% error_box errors size="sm" extra_class="flex gap-1 me-2" extra_attr="role" attr_value="alert" %}
```

This is the message box. `partials/form_error_summary.html` is the "Please check these fields" link row and stays an include. The generic list, kanban, group-by, timeline, field-selection, quick-filter, custom-stages, inline-edit and single-form templates use this tag, as do the error alerts of several other apps (mail, core, workflow, reports, WhatsApp, leads).

## `{% status_badge %}`

Renders `components/_status_badge.html`. `variant` is `success`, `danger`, `warning`, `info`, or `neutral`. `icon` is `check`, `cross`, `dot`, or left off. An unknown variant or icon raises `ValueError`.

```django
{% status_badge _("Enabled") variant="success" icon="check" %}
{% status_badge _("Disabled") icon="cross" %}
```

Used on the calls, meeting, and Google Calendar integration settings, opportunity splits, team selling, and the Zoom pill in meeting user settings.

Six more templates drew their own pill markup and now use the tag (v1.20.0, `a6241a5ec`), so the same status looks the same on every page and a change to the pill is made once:

| Template | Pills |
|----------|-------|
| `meeting/meeting_user_settings.html` | Google Meet "Enabled", Microsoft Teams "Connected" (green, check icon, like Zoom) |
| `reviews/review_job_modal.html`, `reviews/review_job_field_modal.html` | Approved (success), Rejected (danger), Pending (neutral) |
| `opportunities/select_closed_stage.html` | Won (success), Lost (danger) |
| `common/message_fragment.html` | the `badge` (danger) and `success_badge` (success) variants returned by the stage message fragment |
| `form_layouts/partials/layout_view_list.html` | Shown (success, `dot`), Hidden (neutral, `dot`); no fixed width any more |

The pills now use the shared padding and shades, so they are slightly different in size and tone from the hand-written ones. The import mapping pills (Mapped, Auto Mapped, Not Mapped) are not changed: they use the primary colour and `import_wizard.js` rewrites their classes and finds the unmapped ones by class name.

## `{% breadcrumb_nav %}`

Renders `components/_breadcrumbs.html`. The name is `breadcrumb_nav` so it does not hide the `breadcrumbs` variable the views already put in the context.

Each crumb has `name`, an optional `url`, and an optional `active`. The active crumb is the current page and is not a link. A crumb with a url replaces `#mainContent`. Anything else is plain text. A missing or empty list still renders the nav.

```django
{% breadcrumb_nav breadcrumbs %}
```

Call sites: `dashboard_list_view.html` and `report_list_view.html` (when the view sets `folder_page`).

## `{% hx_anchor %}`

Renders `components/_hx_anchor.html`. The label is escaped. `href` defaults to `""`.

`variant="submenu"` is the sidebar link and the only variant that receives the default HTMX attributes: `hx-trigger="click"`, `hx-target="#mainContent"`, `hx-select="#mainContent"`, `hx-swap="outerHTML"`, `hx-push-url="true"`. `active=True` marks the current page (`text-primary-600`, `before:opacity-100`).

`variant="base"` is the dropdown item (`hover:text-primary-600 transition duration-300 text-sm px-3 py-1.5`). It does not receive those defaults. With no variant, pass `class`.

```django
{% hx_anchor _("All Folders") variant="submenu" active=True hx_get=url %}
{% hx_anchor _("Change Chart") variant="base" hx_get=url hx_target="#modalBox" hx_swap="innerHTML" hx_on_click="openModal();" %}
```

Do not put `{{ }}` or `{% url %}` inside the tag. Assign the URL, then append with [`concat`](url_filters.md) when the page loads `reports_tags`.

`partials/dashboard_sidebar.html` holds the four dashboard sidebar links. These pages include it:

| Page | `active` |
|------|----------|
| All dashboards (`DashboardListView`) | `all_dashboards` |
| All folders and the page of a folder | `all_folders` |
| Favourite folders | `folders` |
| Favourite dashboards | `dashboards` |

All five pages render `dashboard_list_view.html`; the view gives `sidebar_active` (passed as `active`) and `folder_page` (folder pages show the breadcrumb trail).

`active|eq:"all_dashboards"` comes from [`eq`](misc_tags.md) and is what sets `active=True` on that one link.

`partials/report_sidebar.html` is the same menu for reports. These pages include it. They do not load `reports_tags`, so each link uses Django's `add` for `url|add:"?"|add:request.GET.urlencode`.

| Page | `active` |
|------|----------|
| All reports (`ReportsListView`) | `all_reports` |
| All folders and the page of a folder | `all_folders` |
| Favourite folders | `folders` |
| Favourite reports | `reports` |

All five pages render `report_list_view.html`; the view gives `sidebar_active` (passed as `active`) and `folder_page` (folder pages show the breadcrumb trail).

`report_detail.html` does load `reports_tags`, so its chart menu uses `concat`. All four items are `variant="base"`:

| Item | How the tag is built |
|------|----------------------|
| Change Chart | `hx_get=change_chart_url\|concat:"?total="\|concat:total_groups_count`, then `hx_target="#modalBox"` and `hx_swap="innerHTML"` |
| Export as PDF | `{% with chart_id=report.pk\|stringformat:"s" %}`, then `hx_on_click` joins `chart-` and `report_` with that id |
| Export as PNG | Same `chart_id`, joined into `EChartsConfig.exportChart(...)` |
| Add to Dashboard | Rendered only when `total_groups_count > 0`. `hx_get` is `report_to_dashboard_url\|concat:"?report_id="\|concat:report.pk` and opens `#modalBox` |

## `{% btn %}`

Not an inclusion tag. `body` reads until `{% endbtn %}`. Colour tokens are `primary` and `outline`. Other keywords go through `HX_TAGS`.

```django
{% btn type="submit" %}
{% btn _("Add") type="button" hx_get=url hx_target="#modalBox" hx_swap="innerHTML" hx_on_click="openModal()" %}
{% btn _("Merge") type="submit" hx_post=url hx_on__after_request="closeModal();" %}
```

---

## Summary

| Tag | Role |
|-----|------|
| `HX_TAGS` / `html_attr_name` | Keyword to HTML attribute, including `hx-on:click` |
| `reload_button` | Hidden button that refreshes one container |
| `modal_header` | Title bar and close icon |
| `spinner` | Theme-coloured loading ring |
| `error_box` | Shared red error box (`xs` under a field, `sm` on a form) |
| `status_badge` | Enabled / disabled pill |
| `breadcrumb_nav` | Folder trail |
| `hx_anchor` | Sidebar link (`submenu`) or dropdown item (`base`) |
| `btn` | Primary or outline button, with optional `{% endbtn %}` |
