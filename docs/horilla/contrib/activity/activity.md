# Horilla Activity app — deep dive (`horilla.contrib.activity`)

## What this app does

- Central **Activity** model for **events**, **meetings**, **tasks**, and **log calls** in one table (discriminated by `activity_type`).
- Links each row to **any registered record** via `HorillaContentType` + `object_id` + `GenericForeignKey` (`related_object`), limited by the **`activity_related`** feature registry (see `registration.py`).
- Surfaces in the UI under the **Schedule** sidebar section (sub-section menu) with HTMX navigation into `#mainContent`.
- Exposes a **REST API** under `/activity/` for external clients.

---

## App startup (`apps.py`)

`ActivityConfig` (`AppLauncher`):

| Setting | Value |
|---------|--------|
| `name` | `horilla.contrib.activity` |
| `label` | `activity` |
| `verbose_name` | Activity |
| `url_prefix` | `activity/` |
| `url_module` | `horilla.contrib.activity.urls` |
| `url_namespace` | `activity` |
| `auto_import_modules` | `registration`, `methods`, `menu`, `signals` |

`get_api_paths()` registers `/activity/` → `horilla.contrib.activity.api.urls` (`activity_api`, namespace `activity`).

`signals.py` is imported at startup but currently contains **no receivers** (reserved for future hooks).

---

## Feature registration (`registration.py`)

- **`register_feature("activity_related", "activity_related_models")`** — other apps register models under this key so they appear as valid **related** types for activities (`limit_content_types` on `Activity.content_type`).
- **`register_model_for_feature(..., model_name="Activity", features=[...])`** — Activities participate in **global search**, **automations**, **mail templates**, **export**, **notification templates**, **reports** (`report_choices`) and **dashboards** (`dashboard_component`).

Without `register_model_for_feature`, the four-layer permission system would not expose standard `activity.*` permissions for `Activity`.

---

## Menu (`menu.py`)

`ActivitySubSection` is registered with `@sub_section_menu.register`:

- **`section`** = `"schedule"` (groups with other schedule apps in the sidebar).
- **`app_label`** = `"activity"` (identity for ordering/placement).
- **`position`** = `2`.
- **`verbose_name`** / **`icon`** — user-visible label and `/assets/icons/activity.svg`.
- **`url`** — `reverse_lazy("activity:activity_view")`.
- **`attrs`** — `MAIN_CONTENT_HX_ATTRS` so list/detail loads via HTMX into the main shell.
- **`perm`** — `["activity.view_activity", "activity.view_own_activity"]` (either permission allows the menu entry; row-level **own** filtering still applies in views via `OWNER_FIELDS`).

---

## Model: `Activity` (`models.py`)

### Base and tenancy

- Extends **`HorillaCoreModel`** (`company`, audit fields, `is_active`, etc.).
- **`OWNER_FIELDS = ["owner", "assigned_to", "participants", "meeting_host"]`** — enables **view_own_** / **change_own_** / **delete_own_** filtering in list views and APIs. Participants and the meeting host are owners, so a meeting activity matches the calendar for those users.

### Polymorphic shape

- **`activity_type`** — `event` | `meeting` | `task` | `log_call`.
- **`status`** — workflow states (`not_started`, `scheduled`, `in_progress`, …); indexed for reporting and list filters.
- **Common fields** — `subject`, `description`, datetimes, `location`, `is_all_day`, M2M **`assigned_to`** / **`participants`**, FK **`meeting_host`**, FK **`owner`**.

### Generic relation

- **`content_type`** → `HorillaContentType`, limited to **`activity_related_models`**.
- **`object_id`** + **`related_object`** — the business record this activity is about (user, lead, contact, etc., depending on what apps register for `activity_related`).

### Type-specific columns

- **Meeting** — `is_online`, `meeting_provider`, `meeting_url` (generated on save), `meeting_host`, M2M `participants`, `external_participants` (JSON email list), `reminder`, FK `mail_template` (invitation override).
- **Task** — `task_priority`, `due_datetime`, `recipient_email`.
- **Log call** — `call_type`, `call_duration_display` / `call_duration_seconds` (computed in `save()` from `HH:MM:SS`; the log call form no longer shows the duration), `call_purpose`, `notes`.
- **Calendar sync** — `google_event_id` (indexed; excluded from user-facing forms).

### Indexes

Composite-friendly indexes on `activity_type`, `created_at`, `status`, `start_datetime`, `due_datetime` for list dashboards and calendar views.

### Validation (`clean()`)

`Activity.clean()` holds the date rules once, for the model forms and for Edit Details (which calls the model's `clean()` before saving). `_date_errors()` rejects a start, end or due date in the past (by day only for an all-day activity that is not online), requires the end after the start, and skips a value unchanged from the saved row, so an overdue activity can still be edited; one minute of tolerance covers forms that post minutes only. `clean()` also requires an outgoing mail configuration when `mail_template` is set. The forms no longer copy these checks.

### URL helpers

`get_detail_url`, `get_edit_url` (per-type named URLs), `get_activity_edit_url`, `get_delete_url` — used by generics, timeline rows, and mail templates. `get_start_date` and `get_end_date` return the real dates for all-day meetings and events, shown in the user's date format.

### List / inline UI

- **`status_col`** / **`get_status_update_html`** — render partials via `render_template()` for inline status changes in list views. The status dropdown is always rendered and is disabled (read-only) for a user without change access.
- **`view_access_parent()`** returns `related_object`, and **`can_user_view(user)`** is the `owner_method` hook that decides whether the user may open the activity's detail page.

---

## Permissions (`methods.py`)

Activities follow the record they are listed on, as the record's other tabs do.

| Action | Rule |
|--------|------|
| Add | Needs the right to change the record the activity is for (global change, own permission on a record the user or a subordinate owns, or a per-record grant); no activity permission. An activity tied to no record needs `add_activity` or `add_own_activity`. `ActivityOwnerPermissionMixin.has_permission` reads the record from the address (`object_id`, `model_name`, `app_label`) or the posted `content_type` and `object_id`. The Add buttons on the Activity tab and Call Now follow the same rule |
| Edit, status change | `can_change_activity(user, activity)`: the activity's own permission (`change_activity`, or `change_own_activity` on an activity the user owns or is assigned), or change access to the record it is listed on |
| Delete | `can_delete_activity(user, activity)`: the same, but through a per-record grant it needs that grant's delete level (`check_child_delete_access(..., strict_grants=True)`) |
| Open the detail page and tabs | `activity_view_required` (dispatch decorator): the activity's view permission, or the right to view the record it is listed on |

`hide_unless_can_change_activity` and `hide_unless_can_delete_activity` are the `hidden_if` hooks of the Edit and Delete row actions. `ActivityStatusUpdateView` refuses the update with a message when `can_change_activity` is false. The activity tabs and the Email list on a record show every row of the record when access comes from the record itself, not only rows the user owns.

---

## Forms (`forms.py`)

All activity create/update modals use **`OwnerQuerysetMixin, HorillaModelForm`** (see [single-step form base](../generics/forms/single_step.md)).

### HorillaModelForm layout (`field_order` + `Meta`)

Each dedicated form class now uses:

| Pattern | Purpose |
|---------|---------|
| `field_order` | Default field order for `HorillaSingleFormView` |
| `Meta.fields = "__all__"` | All `Activity` columns unless excluded |
| `Meta.exclude` | Hide columns for **other** activity types (and computed/system fields) |
| Auto `HORILLA_FORM_EXCLUDE` | `company`, `is_active`, `created_at`, `updated_at`, `created_by`, `updated_by`, `additional_info` — do **not** repeat these in `Meta.exclude` |

Shared **computed / system** fields (listed in `exclude` where relevant):

| Field | Reason |
|-------|--------|
| `meeting_url` | Set on save when an online meeting is generated |
| `external_participants` | Filled in `clean()` from `external_participants_email` POST key |
| `call_duration_seconds` | Set in `Activity.save()` from `call_duration_display` |
| `google_event_id` | Google Calendar sync only; pull sync maps datetimes in `google_calendar/sync.py` (`end_dt = max(end_dt, start_dt)` guard) — see [../calendar/calendar.md](../calendar/calendar.md#google-calendar-sync-google_calendarsyncpy) |

`__init__`, `clean()`, HTMX paths, and helper methods are unchanged from the prior implementation; only `field_order` and `Meta` were updated to match the Horilla 1.10 form pattern.

### Form classes

| Class | View | Purpose |
|-------|------|---------|
| `MeetingsForm` | `MeetingsCreateForm` | Dedicated meeting modal |
| `LogCallForm` | `CallCreateForm` | Log call modal |
| `EventForm` | `EventCreateForm` | Event modal |
| `ActivityCreateForm` | `ActivityCreateView` | Multi-type create/edit (calendar, New activity) |

Named URL routes (for reference): `activity:meeting_create_form`, `activity:meeting_update_form`, `activity:call_create_form`, `activity:call_update_form`, `activity:event_create_form`, `activity:event_update_form`, `activity:activity_create_form`, `activity:activity_edit_form`.

### `MeetingsForm`

- **`field_order`**: `object_id`, `content_type`, `title`, `subject`, `status`, `owner`, `participants`, `meeting_host`, `start_datetime`, `end_datetime`, `is_all_day`, `is_online`, `location`, `meeting_provider`, `reminder`, `mail_template`, `activity_type`.
- **Location** is optional (no in-person location check); **Meeting Provider** is removed from the form for in-person meetings and shown only for online ones. The Online Meeting toggle redraws the form without errors, and switching All Day keeps the values already entered, including the owner.
- **`Meta.exclude`**: task/call/event-only fields plus `meeting_url`, `external_participants`, `google_event_id` (see `forms.py`).
- **Extra field**: class-level `meeting_provider` `ChoiceField` (choices filled in `__init__` from connected Zoom / Google Meet / Teams). **Google Meet** is offered only when the user has a connected `GoogleCalendarConfig` **and** a `UserMeetingConfig(user, provider="google_meet")` row (enabled under My Settings → Meeting); the same gate applies in `ActivityCreateForm`.
- **HTMX**: hardcoded `/activity/meeting-create-form/` and `/activity/meeting-update-form/<pk>/` paths on `is_all_day` / `is_online`; `is_online` POST uses `_toggle_field=is_online`.
- **`__init__`**: uses `kwargs.pop("request")` as `self._request` for provider lookup (legacy pattern on this form).

### `LogCallForm`

- **`field_order`**: `object_id`, `content_type`, `subject`, `owner`, `call_purpose`, `call_type`, `status`, `notes`, `activity_type`.
- **`Meta.exclude`**: meeting/event/task schedule fields and system fields such as `call_duration_display`, `call_duration_seconds`, `meeting_url`, `google_event_id`.

### `TaskForm`

Marks `title` as required in `__init__` (the model leaves it blank for other types). It has no `clean()` of its own; the due date is checked by `Activity.clean()`.

### `EventForm`

- **`field_order`**: `object_id`, `content_type`, `title`, `subject`, `owner`, `start_datetime`, `end_datetime`, `location`, `assigned_to`, `status`, `is_all_day`, `activity_type`.
- **`Meta.exclude`**: meeting/call/task-specific and system fields.
- **HTMX**: `/activity/event-create-form/` and `/activity/event-update-form/<pk>/` on `is_all_day`; hides start/end datetimes in `__init__` when all-day is checked.

### `ActivityCreateForm`

- **`field_order`**: full cross-type ordering (activity type first, then shared and type-specific columns).
- **`Meta.exclude`**: only `meeting_url`, `external_participants`, `call_duration_seconds`, `google_event_id` (all other type-specific fields stay on the form and are shown/hidden at runtime).
- **`visible_fields`**: `ActivityCreateView.get_form_kwargs()` passes a subset from **`ACTIVITY_FIELD_MAP`** per `activity_type` (`event`, `meeting`, `task`, `log_call`, `email` placeholder).
- **HTMX**: `activity_type` / `content_type` reload via `/activity/activity-create-form/` or edit URL with optional `?view=calendar`; `object_id` Select2 uses `reverse_lazy("generics:model_select2", …)`; meeting branch calls `_configure_activity_meeting_fields(base_url)`.
- **Calendar**: drops `log_call` and `email` from `activity_type` choices when `?view=calendar`.

### Extending activity forms

1. Add the column on `Activity` (or model `_inherit` in an extension app).
2. Add the name to **`field_order`** and remove it from **`Meta.exclude`** on the form class that should show it (or add to `ACTIVITY_FIELD_MAP` for `ActivityCreateForm`).
3. Keep widgets, HTMX, and validation in `__init__` / `clean` on the concrete form (see [form extension](../../extension/form_extension.md)).

---

## Kanban views (`views/core.py`)

| View | Purpose |
|------|---------|
| `AcivityKanbanView` | All-type activity kanban (backward compatible); groups by `status` |
| `AllActivityKanbanTabbedView` | Tabbed kanban — one activity type per tab |

The chart layout is described in [Chart views](#chart-views-viewscorepy--added-in-v1200-week-of-2026-12-07).

## Chart views (`views/core.py`) — added in v1.20.0 (week of 2026-12-07)

The Activities page now offers a **Chart** layout next to List and Kanban (commit `327198427`). It is built the same way as the tabbed kanban: one tab per activity type, one chart per tab.

| Piece | Detail |
|-------|--------|
| `ActivityView` / `ActivityNavbar` | Both gained `chart_url = reverse_lazy("activity:activity_chart_tabbed_view")`, so the layout switcher shows Chart (it loads with `?layout=chart`) |
| `AllActivityChartTabbedView` | `HorillaTabView`, `template_name = "activity_type_tab_view.html"` (same card shell as the list and kanban tabs), `view_id = "activity-chart-type-tabs"`. Tabs `chart-tasks`, `chart-meetings`, `chart-calls`, `chart-events` load `global_task_chart`, `global_meeting_chart`, `global_call_chart`, `global_event_chart` |
| `_make_type_chart_view(activity_type, view_id)` | Factory (like the per-type kanban views) that builds a `HorillaChartView` subclass at import time. `model = Activity`, `filterset_class = ActivityFilter`, `group_by_field = "status"`, `chart_card_height_class = "h-[calc(100vh_-_350px)]"` (fits under the tab bar), `get_queryset()` adds `.filter(activity_type=<type>)`, `search_url` -> `activity:activity_tabbed_view`, `main_url` -> `activity:activity_view`. Class name, qualname and `view_id` are set to `view_id` |
| `GlobalTaskChartView`, `GlobalMeetingChartView`, `GlobalCallChartView`, `GlobalEventChartView` | `activity_type` values `task`, `meeting`, `log_call`, `event` |

All five views require `htmx_required` and `activity.view_activity` or `activity.view_own_activity` (`permission_required_or_denied`) plus login.

URLs (namespace `activity`):

| Name | Path |
|------|------|
| `activity_chart_tabbed_view` | `activity-chart-tabbed-view/` |
| `global_task_chart` | `global-task-chart/` |
| `global_meeting_chart` | `global-meeting-chart/` |
| `global_call_chart` | `global-call-chart/` |
| `global_event_chart` | `global-event-chart/` |

Supporting changes in the generic chart view (`horilla/contrib/generics`):

- `HorillaChartView.chart_card_height_class` (default `"h-[calc(100vh_-_230px)]"`, the full-page height) is passed to the template as `chart_card_height_class`, like `HorillaKanbanView.height_kanban`. A chart inside another view such as a tab overrides it.
- `chart_view.html` now gives its controls, loading indicator and actions button ids that include the view id (for example `chartTypeSelect-globaltaskchartview`, `chartTypeSelect-globalmeetingchartview`). Previously fixed ids clashed when two tabs were loaded into one page, so a control in one tab could pick up the other tab's element. The `hx-include` lists and the select2/htmx setup use the same ids.

Default chart: activities of that type counted per `status`. For example with 3 completed and 2 in-progress tasks the task tab shows `{"Completed": 3, "In Progress": 2}`, and the meeting tab ignores them.

### `AcivityKanbanView.update_kanban_item` override

The generic kanban POST handler normally re-renders `partials/kanban_blocks.html` inline. Activities override this because the view registry maps **Activity → one kanban class for all types**, while tabbed UIs each show a single `activity_type`.

After drag-drop:

1. Resolves the model with **`horilla.apps.apps.get_model()`** (not `django.apps`).
2. Type-checks FK group fields with **`horilla.db.models.ForeignKey`** (not `django.db.models`).
3. Saves the status (or FK) change on the item.
4. Returns `<script>$('#reloadButton').click();</script>` so the active tab's kanban reloads instead of swapping a partial that would mix all activity types.

Permission checks use `can_user_modify_item()`; failures also trigger `#reloadButton`.

---

## Detail view tabs

`ActivityDetailViewTabView` builds the tabs on an activity's detail page: **Details**, **Related To**, **Notes & Attachments** and **History**.

### Related To (`ActivityRelatedToTab`)

| Attribute | Value |
|-----------|-------|
| Named URL | `activity:activity_related_to_tab` (`/activity/activity-related-to-tab/<pk>/`) |
| Template | `activity_related_to_tab.html` |
| Access | The activity itself: `view_activity` / `view_own_activity` plus `check_record_access` (owner or assignee for view-own). No permission on the related model is needed to see the related record here |

The tab is listed only when the activity has a related record and the viewer can view the activity (`can_view_related_record`: `check_record_access` on the activity, and the record is in the active company). Access is scoped to the record: an assignee with only `view_own_activity` sees the lead their activity is about, but model-level permission to view all leads is not required, and it gives no access to other leads. The active tab is saved per tab-view path, which all activities share, so `get_context_data` drops a saved active tab that isn't in this activity's tab list. The first tab then loads instead of none.

Shows the record in `Activity.related_object` (Lead, Opportunity, Contact, Account, Campaign, or any other model registered under `activity_related`) inside the activity's detail page:

- **Header strip** with the record type and the record name. The name links to the record's `get_detail_url()` (plus `?section=` from `get_section_info_for_model`, the same way detail breadcrumbs open the right side menu) with HTMX main-content navigation. It is a link only when the viewer passes `check_record_access` on that record and the record is in its model's company-filtered queryset (`is_related_record_visible`). Otherwise its own detail page would 404.
- **Field grid** rendered by the same `HorillaDetailSectionView` subclass registered for the related model (via `_get_section_view_instance`). It uses the same fields, `excluded_fields`, field permissions and saved field selection (`detail_url_name` taken from the record's own detail URL) as that record's own Details tab.
- **Field permissions** on the related model still apply (hidden fields stay hidden).
- **Edit Details** appears only when the viewer can change the related record (`check_update_permission`). It uses the generic bulk-edit form, which saves the related record.
- **Fallback states** (reached only by requesting the tab URL directly, since the tab is hidden in these cases): "not related to any record" when `related_object` is empty, and a no-permission message when the viewer can't view the related record.

When the Edit Details form is cancelled, the request has `HX-Target: details-tab-content`. The view then returns only `details_tab.html`, so the header strip is not duplicated. The Details and Related To tabs both contain a `#details-tab-content` element, so the generic `details_tab.html` / `partials/edit_all_fields.html` target `closest #details-tab-content`. That way each tab's Edit Details, Save and Cancel only update their own tab.

### Related To list column

The All Activities list and the Task / Meeting / Call / Event lists render the **Related To** column with `Activity.related_object_col()`. It shows the same link as the tab header, which requires view access to the related record itself. `SORT_FIELD_MAPPING = {"related_object_col": "related_object"}` keeps the column sortable.

In **Add Column to List**, the column is labelled "Related To" under Visible or Available Fields:

- The column is declared as `(_("Related To"), "related_object_col")`, with a translated label rather than a field name. The column selector's `get_view_columns()` uses the first item of a tuple column as its label as-is, so `("related_object", …)` showed up as "related_object" once the column was removed.
- `ActivityNavbar.column_selector_exclude_fields = ["related_object"]` hides the raw GenericForeignKey. Otherwise it would be a second, plain-text "Related To" option.

Access to the related record's detail URL is centralized in
`horilla.contrib.activity.methods.get_related_record_url(related, user)`
(view access + company-visible queryset + optional `?section=`).
`get_related_record_urls(records, user)` is its batch form for views that link
many records at once: it takes `{key: record}` and returns `{key: url}` with the
same result per record, running the queries per related model instead of per
record. `get_related_record_url()` calls it with a single record. The calendar
event feed uses it for each activity's `relatedUrl` / **Open Related Record**
action — see [calendar](../calendar/calendar.md#query-behavior).

---

## Create/update views (`views/create_view/`)

All four views extend **`HorillaSingleFormView`** with **`ActivityOwnerPermissionMixin`**, **`LoginRequiredMixin`**, and `@method_decorator(htmx_required, name="dispatch")`.

### Common patterns

- **`@cached_property form_url`** — returns the create URL when no `pk` is present, the update URL otherwise (avoids re-computing on every render).
- **Object linking** — `GET` params `object_id`, `model_name`, and `app_label` bind the activity to any registered CRM record (passed via `get_initial()`).
- **Related-object choices** — `ActivityCreateForm.get_related_objects_queryset(user, model_class)` (and `get_select2_queryset` for `object_id`) limits the picker to records the user may change: the whole queryset with `change_<model>`, otherwise records owned by the user and their subordinates with `change_own_<model>`, plus records that grant change access (such as a team role). Superusers see every record, and the content type list offers only models the user may change. The record an activity is already saved against stays selectable on edit (`_saved_related_pk`, `_saved_related_pk_for_request`) so a save never drops the link, and `user_can_use` lets the pickers open for a user who may change the edited activity only through its record. Notification templates can target Activity (`activity/registration.py` lists `notification_template`).
- **HTMX close + tab reload** — `form_valid()` returns a script that reloads the matching activity tab pane (`tab-calls`, `tab-events`, `tab-meetings`, …) via the shared list mixin / `get_main_url()` and calls `closeModal()`. See [Activity tab navigation](#activity-tab-navigation).

### `CallCreateForm` (`views/create_view/call.py`)

| Attribute | Value |
|-----------|-------|
| Form | `LogCallForm` |
| Named URLs | `activity:call_create_form` / `activity:call_update_form` |
| HTMX trigger | Reloads `tab-calls` and closes modal on save |

> **Tab IDs:** After create/delete/bulk, navigation targets the activity tab pane ids (`tab-calls`, `tab-meetings`, …) via the shared list mixin — not legacy `#CallsTab` / `#MeetingsTab` button ids alone. See [Activity tab navigation](#activity-tab-navigation) below.

### `EventCreateForm` (`views/create_view/event.py`)

| Attribute | Value |
|-----------|-------|
| Form | `EventForm` |
| Named URLs | `activity:event_create_form` / `activity:event_update_form` |
| `get_initial()` | Handles `is_all_day` toggle state from GET param, POST data, or existing object |
| `toggle_is_all_day` | GET param `toggle_is_all_day=1` flips the value before re-rendering the form |
| `get_form_kwargs()` | Passes raw GET data as `initial` values to the form |
| HTMX trigger | Reloads the matching activity tab pane (e.g. `tab-events`) and closes modal on save |

### `MeetingsCreateForm` (`views/create_view/meeting.py`)

| Attribute | Value |
|-----------|-------|
| Form | `MeetingsForm` |
| Named URLs | `activity:meeting_create_form` / `activity:meeting_update_form` |
| Toggles | `is_all_day` and `is_online` both handled; `content_type` resolved from `model_name` when missing |
| `_toggle_field` | `"is_online"` — a POST to the form URL with `_toggle_field=is_online` re-renders the form in-place without saving |
| `form_valid()` | Calls `generate_meeting_url()`, sends invitations to participants and external emails, updates external participants list |
| Helper methods | Instance methods bridge to `meeting_helpers` functions |
| HTMX trigger | Reloads the matching activity tab pane (e.g. `tab-meetings`) and closes modal on save |

### Meeting emails and branding

`meeting_helpers.send_meeting_invites()` and Celery `tasks._send_reminder_for_meeting()` set template `company_name` to `str(company)` when a company is available, otherwise **`str(load_branding()["TITLE"])`** from `horilla.utils.branding.load_branding()` (driven by `settings.BRANDING_MODULE`).

### `ActivityCreateView` (`views/create_view/activity.py`)

| Attribute | Value |
|-----------|-------|
| Form | `ActivityCreateForm` |
| Named URLs | `activity:activity_create_form` / `activity:activity_edit_form` |
| Field map | `ACTIVITY_FIELD_MAP` drives visible fields per `activity_type` |
| Calendar mode | `?view=calendar` drops `log_call` and `email` from type choices; pre-fills datetimes |
| Meeting branch | `is_online` partial POST re-renders form; `generate_meeting_url()` + invites on save |

---

## Home dashboard components (`dashboard.py`)

The module registers two entries in `DefaultDashboardGenerator.extra_models` (home page cards): an "Activities" card (order 2) with KPIs `activity_kpi_cards`, charts `create_tasks_by_owner_chart` and `create_task_priority_chart`, and table `open_tasks_table_func` (key `table.tasks_due`); and a second entry (order 6, so it sorts after leads, campaigns and accounts) with `upcoming_meetings_table_func` (key `table.todays_meetings`). Open statuses are `not_started`, `scheduled`, `in_progress`, `waiting`, `deferred`.

Changes in the week of 2026-12-07 (dashboard commits `1fe240f76`, `e7fdab2ff`, `870d19e34`):

- Each KPI card, the priority chart and both tables carry `scopes: SHARED_SCOPES` (`["admin", "manager", "my"]`, imported from `horilla.contrib.dashboard.utils`), so they appear on all three home dashboards instead of the fixed "My Dashboard" list. The owner chart returns `None` for the `my` scope (one person split by person is a single bar).
- KPI links use `generator.list_url(...)` and open the records the card counted. "Tasks Today" now counts all tasks due today (`qs.filter(activity_type="task", due_datetime__date=today)`, not only open ones) and links with the `("due_datetime", "today", "")` condition; meetings and events today use `("start_datetime", "today", "")`; Overdue Tasks links with `due_datetime lt <today>` on open tasks.
- The priority chart passes `url_for` so each bar opens the open tasks of that priority, and `scopes=SHARED_SCOPES`.
- `ActivityFilter.filter_queryset` now ends with `.distinct()`, because filtering on owner, assignees or participants joins many-to-many tables and would repeat an activity once per match.

## Model additions (`models.py`)

- `Activity.FIELD_ICONS`: field name (or display method such as `get_start_date`, `get_meeting_url_display`, `call_duration_display`) to a Font Awesome icon, used beside values on kanban and card views (for example `due_datetime` -> `fa-clock`, `assigned_to` -> `fa-user-check`, `location` -> `fa-location-dot`).
- `Activity.EXPORT_COLUMN_ALIASES`: maps the list-view HTML display columns to plain-text attributes used on export: `status_col` -> `get_status_display`, `related_object_col` -> `related_object`, `meeting_link_col` -> `get_meeting_url_display`. This is what lets the export keep Status, Related To and Meeting Link columns (commit `6be1e52f5`).

## Tests

The tests moved from `horilla/contrib/activity/` into the package `horilla/contrib/activity/tests/` (`__init__.py`, `tests.py`, `test_tour.py`; commit `404a46316`), as the lead app does. Two tests no longer re-import `timedelta` and `timezone` locally (pylint `redefined-outer-name`). `tests.py` holds `ActivityHistoryCreateRowTests`, `AllDayActivityDateTests`, `ActivityEditDetailsDateTests` and the new `ActivityChartTabTests`, which checks that each tab counts only its own type, that dropdown ids carry the view id so tabs do not clash, and that `activity:activity_view?layout=chart` contains the `activity_chart_tabbed_view` URL.

---

## Typical flows

1. User opens **Activities** from the schedule sub-menu → HTMX loads `activity_view` into the shell.
2. User creates a **task** linked to a **lead** → `content_type`/`object_id` set; `owner`/`assigned_to` drive row permissions.
3. Automations or cadences create **Activity** rows (task/call/email) with due dates → same model, different `activity_type`.
4. Global search indexes activity subjects/titles when the feature registry includes the model.

---

## Activity tab navigation

List and create/delete flows keep the user on the **correct activity type tab** after HTMX reloads.

### `get_main_url` (list-view mixin)

`horilla.contrib.activity.views.list_view.mixins` centralises **`get_main_url()`**, which builds the activity shell URL with the active tab query so bulk actions, status updates, and delete views reload the same pane instead of resetting to the first tab.

Tab pane ids used in `activity_tab.html` / create views:

| Activity type | Tab pane id |
|---------------|-------------|
| `log_call` | `tab-calls` |
| `meeting` | `tab-meetings` |
| `task` | `tab-tasks` |
| `event` | `tab-events` |
| email | email tab pane (see template) |

### Status update

`ActivityStatusUpdateView` checks `can_change_activity`, then answers with the refreshed status cell (`activity.status_col()`) plus a script that shows the message "Status changed from `<old>` to `<new>`." (display labels). The list is not reloaded.

### `EmailListView.owner_filtration`

`EmailListView` sets **`owner_filtration = False`**. `HorillaMail` has no `OWNER_FIELDS`, so the base owner filter would incorrectly empty the queryset. The Email tab on a record follows the access to that record, not a mail permission: `dispatch` lets in a superuser or anyone `check_record_access` allows for the record, and the tab lists every mail on it (no `created_by` filter), as the activity tabs do.

### Meeting link errors (`meeting_helpers.generate_meeting_url`)

Link-generation failures are no longer swallowed. For Zoom, a missing/disconnected host account adds a `messages.error` ("Zoom account not connected. Go to My Settings → Meeting to connect."), and an error returned by `oauth.zoom.create_meeting()` is shown as `Zoom: <error>`. Any unexpected exception is written with `logger.exception(...)` and surfaced as "Failed to generate meeting link: …". The function still returns `""` on failure so the meeting saves without a link.

### Parent-record full permission

Users with full change/view permission on the **parent** CRM record can list that
record's Task / Meeting / Call / Event activity tabs (`list_view/mixins.py`
`dispatch`), not only rows they own.

Meeting invite send (`meeting_helpers.send_meeting_invites`) handles missing
optional context without raising `TypeError` when composing invite emails.

---

## Adding a tab to the Activity tab from another app

The Activity tab's side menu (Tasks, Meetings, Call, Email, Events) accepts extra tabs from other apps through the normal view extension mechanism (`_inherit_view`), the same way the Cadence app adds its detail tab. `HorillaActivitySectionView` puts an empty `extra_tabs` list in its context; an extension appends to it.

```python
from horilla.extension.view import ViewExtension

class MyActivityTabExtension(ViewExtension):
    _inherit_view = "horilla.contrib.activity.views.core.HorillaActivitySectionView"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if wanted_for(self.object):
            context["extra_tabs"].append({
                "id": "my-tab",                    # pane id becomes tab-my-tab
                "title": _("My Tab"),
                "url": reverse("myapp:my_tab", kwargs={"pk": self.object.pk}),
                "icon_class": "fa-solid fa-star",  # or "icon_template": "myapp/icon.html"
            })
        return context
```

Put the extension in a module the app imports at startup (for example `view_extensions`, listed in the app's `auto_import_modules`). `activity_tab.html` renders each tab as a side-menu item and an empty pane. The menu item carries `hx-get="{{ tab.url }}" hx-trigger="click once"`, so `url` is fetched into the pane the first time the tab is opened and heavy content loads only when wanted. No JavaScript is needed. The WhatsApp app (`horilla/contrib/whatsapp/view_extensions.py`) is a working example.

## UI details — call sub-tab styling (`activity_tab.html`)

The **Pending Calls** and **Completed Calls** sub-tab buttons inside the activity tab include the `cursor-pointer` CSS class. This ensures the browser renders a pointer cursor on hover, giving users a consistent clickable affordance on both sub-tabs without requiring any JavaScript.

---

## Related documentation

- Core models and `HorillaContentType`: [../core/models.md](../core/models.md)
- Feature registry: [../core/Registry/feature.md](../core/Registry/feature.md)
- **`HorillaModelForm` (single-step forms)**: [../generics/forms/single_step.md](../generics/forms/single_step.md)
- **`HorillaSingleFormView`**: [../generics/views/toolkit/single_form_builder.md](../generics/views/toolkit/single_form_builder.md)
- Form extension (`_inherit_form` plan): [../../extension/form_extension.md](../../extension/form_extension.md)
- Meeting integration (URLs, OAuth): [../meeting/meeting.md](../meeting/meeting.md)
- Google Calendar pull/push sync: [../calendar/calendar.md](../calendar/calendar.md#google-calendar-sync-google_calendarsyncpy)
- Generics list/detail patterns: [../generics/views/list.md](../generics/views/list.md), [../generics/views/details.md](../generics/views/details.md)
- Module version metadata: `horilla/contrib/activity/__version__.py`
