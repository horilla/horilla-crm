# Horilla Calendar app — deep dive (`horilla.contrib.calendar`)

## What this app does

- **User preferences** for calendar display and sync.
- **Availability** blocks for scheduling.
- **Custom calendars** and **conditions** (org-defined views/filters).
- **Google Calendar** OAuth-style settings and per-user/config rows for sync.
- Exposes **REST API** at `/calendar/` for SPA or integrations.

---

## App startup (`apps.py`)

`CalendarConfig`:

| Setting | Value |
|---------|--------|
| `url_prefix` | `calendar/` |
| `url_namespace` | `calendar` |
| `auto_import_modules` | `registration`, `menu`, `signals` |
| API | `/calendar/` → `horilla.contrib.calendar.api.urls` |

---

## Feature registration (`registration.py`)

- Registers the **`custom_calendar`** feature with registry key **`custom_calendar_models`** (`auto_register_all=False`). Apps opt in models that can participate in custom calendar definitions.

## Menu (`menu.py`)

Registers main / floating entries for the calendar shell view and Google settings (see source for `reverse_lazy` names, icons, and `perm` strings).

---

## Models (`models.py`) — overview

### `UserCalendarPreference`

Per-user defaults: visible calendars, time slot length, week start, sync toggles, etc. (see field definitions in `models.py`).

### `UserAvailability`

Recurring or dated availability windows; used when suggesting meeting times or conflict detection.

### `CustomCalendar` / `CustomCalendarCondition`

Organizations define named calendars and rule rows (similar spirit to report conditions) to filter which activities or events appear. `CustomCalendar`, `UserCalendarPreference`, `UserAvailability` and `GoogleCalendarConfig` are `@permission_exempt_model`. Custom calendars need no permission: every user can create, edit and delete their own, `views/custom_calendar.py` limits access to calendars the user owns, and the add, edit and delete buttons in `calendar.html` always show. The calendar preference and availability APIs follow the owner through `own_records_field` (see [permission_registry.md](../../registry/permission_registry.md)).

### `GoogleIntegrationSetting` / `GoogleCalendarConfig`

Store integration credentials/config scopes and mapping between Horilla users and Google calendars. Used by views under `templates/google_calendar/` and sync tasks.

`GoogleIntegrationSetting` is a **company-scoped toggle** plus an access rule: all users, specific roles, or specific users (`access_type`, `allowed_roles`, `allowed_users`). `user_can_access(user, company)` is true only when the integration is on and the user is in that set. `user_has_menu_access(request)` is the menu condition. Both resolve the row through request-local cache then the [per-company settings cache](../utils/company_settings_cache.md) (`CACHE_NAMESPACE = "calendar.google_integration"`). Invalidate on `save` / `delete`. Meeting offers Google Meet only when this check passes.

All primary models extend **`HorillaCoreModel`** unless noted otherwise in code—company isolation applies.

---

## Signals (`signals.py`)

Used for:

- Auto-pushing `Activity` and `UserAvailability` creates/updates/deletes to
  Google Calendar (when the user is connected).
- Invalidating caches when preferences change.

Push work is enqueued onto a **single daemon worker thread**
(`_run_in_thread` → `_google_push_queue`) so the request returns immediately.
The worker closes its DB connection around each job to avoid holding a SQLite
lock during Google API I/O.

**Tests:** when `manage.py test` is on `sys.argv`, `_run_in_thread` is a no-op.
Otherwise the background worker races the test transaction and surfaces
`database table is locked: activity_activity` noise (and flaky failures) on
SQLite.

(Read `horilla/contrib/calendar/signals.py` for the authoritative list of senders.)

---

## Google Calendar sync (`google_calendar/sync.py`)

Pull sync maps Google Calendar events into `Activity` rows via `_upsert_activity_from_google(gevent, config)`.

### Datetime handling on pull

| Step | Behavior |
|------|----------|
| Parse | `start_dt` / `end_dt` from Google `start` / `end` via `_parse_google_datetime` |
| All-day | When Google sends date-only start, normalize to `09:00`–`10:00` on that day and treat as timed |
| End guard | `end_dt = max(end_dt, start_dt)` so end is never before start (covers malformed or equal Google payloads) |

Other pull rules in the same helper:

- **Type:** `extendedProperties.private.horilla_event_type` first, else map Google `eventType` (`default` → `event`, `focusTime` / `outOfOffice` / `workingLocation` → `task`).
- **Subject:** strip Horilla push prefixes (`[Task]`, `[Event]`, etc.) from `summary`.
- **Status:** preserve existing Horilla `completed` status; Google events do not carry completion state.
- **Skip:** `birthday`, `fromGmail` event types are not imported (handled by caller).

Push and token refresh logic live in the same module; see source for `_push_activity_to_google` and sync entry points.

---

## Forms (`forms.py`)

### `CustomCalendarForm` (`HorillaModelForm`)

- **`field_order`**: `name`, `color`, `module`, `start_date_field`, `end_date_field`, `display_name_field`, `is_selected`
- **`Meta.fields = "__all__"`**, **`Meta.exclude = ["user"]`** — `user` is set on create in the view, not on the form
- **`htmx_field_choices_url`**: `generics:get_model_field_choices`
- **`__init__`**: HTMX GET reload merges query params into `initial`; date/display field choices rebuilt from selected `module` (unchanged)

### Other forms

- **`GoogleSyncDirectionForm`** / **`GoogleCredentialsUploadForm`** — plain `forms.Form` / `ModelForm`; not part of the `__all__` refactor

See [single-step form base](../generics/forms/single_step.md) for `HORILLA_FORM_EXCLUDE` on `HorillaModelForm`.

---

## Templates and UX

- Main shell calendar: `horilla/contrib/calendar/templates/calendar.html` (extends project layout; HTMX loads events).
- Google settings partials: `templates/google_calendar/`.

### Activity popup actions

Clicking an activity opens a popup with **Mark as Complete**, **Edit**, **Delete** and **Info** (activity detail), each shown per what the user may do on that activity (`canChange` / `canDelete`, below). **Open Related Record** (external-link icon) opens the record in `Activity.related_object` (e.g. the Lead) on its own detail page, so the user can add a note, log a call or create a follow-up activity there.

- The URL comes from the event's `relatedUrl` key. `GetCalendarEventsView` builds it via `_related_record_urls()`, which calls `get_related_record_urls()` in `horilla.contrib.activity.methods` (the batch form of `get_related_record_url()`, the helper behind the activity's **Related To** tab and list column). It is set only when the user passes `check_record_access` on the related record and the record is in the active company. Otherwise it is `""` and the action is not rendered.
- The calendar only knows the generic `related_object`. It doesn't import any related model (e.g. `horilla_crm` leads), so it works for any model registered under `activity_related` that has `get_detail_url()`.
- The link uses the same HTMX navigation as the Related To link (`hx-select-oob="#sideMenuContainer"` so the record's module opens in the side menu). `showPopup()` calls `htmx.process()` on the popup content so the `hx-*` attributes work.
- Keep `relatedUrl` and the popup action in sync with **Color by: Status** changes: that feature must not drop the related-record key or the Open Related Record markup when editing the event payload / popup.

### Color by: Type / Status

The sidebar has a **Color by** toggle. **Type** (the default) keeps each event in its calendar's color and shows the **My Calendars** list. **Status** colors activities (task, event, meeting) by whether their status is `completed` (default green `#10B981`) or anything else (default orange `#F97316`), and swaps the list for a **Status colors** legend with a color picker for each.

- Unavailability and custom calendar events have no status, so they keep their calendar color in both modes.
- Coloring is client-side in `eventDidMount`, from the `status` key that `GetCalendarEventsView` already returns; month-view event dots are recolored too. Switching mode or picking a color calls `refetchEvents()` instead of reloading the page, and **Mark as Complete** recolors through its existing `#reloadMainContent` reload.
- The mode is saved per browser in `localStorage` (`calendarColorBy`).
- The two status colors are saved per user like the type colors, as `UserCalendarPreference` rows with `calendar_type` `status_completed` / `status_pending` (defaults in `DEFAULT_STATUS_COLORS`) and `is_selected=False`: they hold a color only and are never fetched as a calendar.

### Show: Mine / Team

The sidebar's **Show** toggle switches between **Mine** (the default) and **Team**, so a manager can see what was scheduled for their team and for whom. It only changes which activities are loaded: events are drawn the same way, and the popup shows the same details.

- **Mine** is unchanged: the activities the user is assigned to, takes part in (`participants`), owns or hosts (`meeting_host`).
- **Team** adds the activities the user may see in the **All Activities** list, by the same rule as `HorillaListView.get_queryset` (`_calendar_activities()`):
  - `activity.view_activity`: every activity in the active company.
  - `activity.view_own_activity`: those whose `owner`, `assigned_to`, `participants`, or `meeting_host` (`Activity.OWNER_FIELDS`) is the user or anyone in a subordinate role (`get_allowed_user_ids()`, through `Role.parent_role`), plus any `granted_access_filter`.
- The toggle is rendered only when Team shows more than Mine (`_team_scope_available()`): with `view_activity`, or with `view_own_activity` and at least one subordinate. Every non-superuser gets `view_own_activity` by default, so a manager whose role has sub-roles gets the toggle with no extra setup; seeing the whole company needs `view_activity`.
- `GetCalendarEventsView` checks this again on every request: `scope=team` from a user the toggle isn't rendered for gets Mine.
- Every activity event, in Mine and in Team, carries `canChange` (`can_change_activity()`) and `canDelete` (`can_delete_activity()`, and never for an email) from `horilla.contrib.activity.methods`: the activity's own permission, or change access to the record it is listed on. The popup hides **Mark as Complete** and **Edit** without `canChange`, and **Delete** without `canDelete`, matching the All Activities list's row actions.
- Custom calendars are the same in both. Unavailability blocks in Team come from `_unavailability_user_ids()`: everyone in the active company for a superuser or `activity.view_activity`, otherwise the user and the users in subordinate roles (`get_allowed_user_ids()`), so a manager sees the team's blocks view-only; a Members filter narrows them to the chosen users.
- The choice is saved per browser in `localStorage` (`calendarScope`). It is restored before the calendar is created, because FullCalendar loads its first events in its constructor.

### My Calendars selection

Which standard types (`task`, `event`, `meeting`, `unavailability`) are checked is saved per user and company in `UserCalendarPreference.is_selected`. A type with no row counts as checked, so a new user sees all four.

- `SaveCalendarPreferencesView` unselects the user's rows, then selects the checked types. An unchecked type without a row gets one with `is_selected=False` and its color from `DEFAULT_CALENDAR_TYPE_COLORS` (`_save_unchecked_calendar_types()`); otherwise it would show as checked again after the reload.
- **Display This Only** saves the same way, so the choice is still applied the next time the calendar opens.
- `GetCalendarEventsView` called without `calendar_types[]` applies the same rule. Unchecking everything (the **My Calendars** box) fetches no events.
- The status color rows are not calendar types. Saving a selection never adds, selects or recolors them.

## Query behavior

`CalendarView` loads the user's standard calendar preferences once and builds a
`calendar_type` map in memory. Do not call `preferences.filter(...).first()`
inside the four-calendar loop because each filtered queryset issues another
database query.

`GetCalendarEventsView` prefetches `Activity.assigned_to` for the combined
activity queryset and serializes `assigned_to.all()` from the prefetch cache.
Using `activity.assigned_to.values(...)` in the event loop bypasses that cache
and creates one user query per activity. Keep the response keys unchanged when
optimizing this path: `id`, `first_name`, `last_name`, and `email`.

It also prefetches `Activity.related_object` (one query per related model) for
`relatedUrl`, and checks all related records of the response together with
`get_related_record_urls()`. Per related model that is one visibility query,
plus one query per owner field for a `view_own` user (the `OWNER_FIELDS` that
`check_record_access` reads are prefetched), instead of a few queries per
record. Do not call `get_related_record_url()` per event. The one remaining
per-record query is a model's optional `has_granted_access` hook (e.g.
Opportunity team members), reached only for records the user doesn't own.

A month view can hold over a thousand events, so per-event work adds up even
without queries. The loop reads `activity_type_display` / `status_display` from
label maps built once per request (`_choice_labels()`), because
`get_<field>_display()` rebuilds and translates the choice labels on every call.
It builds `url`, `deleteUrl` and `detailUrl` with `_pk_url()`, which reverses
each Activity URL method once for a placeholder pk and puts each event's pk in
its place. Both return exactly what the Activity methods return, so the JSON
payload doesn't change.

It loads only the activities in FullCalendar's visible range, sent as `start`
and `end` (ISO 8601) by the event source and by the two calendar-checkbox
handlers (`calendarEventsQuery()` adds them, plus `scope=team` in the Team
view). `_requested_range()` widens the range by a day on each side, because
FullCalendar gives events without a usable end a default length and snaps
all-day events to whole days. The overlap uses the same
`start_datetime` → `due_datetime` → `created_at` fallbacks as the event payload.
A missing, malformed or reversed range loads every activity, as before.

In the Team view, `select_related("owner")` lets `check_record_change_access()`
read each owner without a query per activity (`assigned_to` is prefetched).

These optimizations target the calendar shell and its AJAX event request. Use
`python manage.py check` and inspect both `/calendar/calendar-view/` and
`/calendar/calendar-events/` when changing related-object loading.

## Malformed request bodies (changed in v1.20.0, week of 2026-12-07)

Both JSON endpoints read the body with `json.loads(request.body)`. They used to answer any parsing failure with a 500 from the catch-all handler. Commit `07f411c32` makes them answer a clear **400** `{"status": "error", "message": "Invalid request body"}`:

| Endpoint (URL name) | View | 400 cases |
|---------------------|------|-----------|
| `calendar:mark_completed` (`mark-completed/`) | `MarkCompletedView.post` (`views/calendar_events.py`) | body is not valid JSON (for example form-encoded; `JSONDecodeError` and `UnicodeDecodeError` are `ValueError`s); JSON that is not an object (a list or a number); `event_id` or `status` of the wrong type or a number too large for the database (`ValueError`, `TypeError`, `OverflowError`) |
| `calendar:save_calendar_preferences` (`calendar-save-preference/`) | `SaveCalendarPreferencesView.post` | not valid JSON; JSON that is not an object; values of the wrong type (`ValueError`, `TypeError`) |

Unchanged behaviour of `MarkCompletedView`: missing `event_id` or `status` returns 400 "Missing event_id or status"; an unknown status returns 400 "Invalid status"; a missing activity returns 404 (message from `Activity.DoesNotExist`); no `can_change_activity` or no `readwrite` field permission on `status` returns 403; any other unexpected exception still returns 500 with the exception text.

## Tests

The calendar tests moved to the package `horilla/contrib/calendar/tests/` (`__init__.py`, `tests.py`, `test_tour.py`; commit `3cda0afaf`). Because they no longer sit next to the app code, `tests.py` uses absolute imports (`horilla.contrib.calendar.models` and so on) instead of relative ones such as `from .models`.

---

## Views package

`views.py` is a package. `views/__init__.py` re-exports the public views:

| Module | Views |
|--------|--------|
| `views/core.py` | `CalendarView` (also sends `display_formats`, see below), `SaveCalendarPreferencesView`, `ActivityAssigneesView` |
| `views/calendar_events.py` | `GetCalendarEventsView`, `MarkCompletedView` |
| `views/custom_calendar.py` | custom calendar form and delete: no permission needed, limited to calendars the user owns |
| `views/unavailability.py` | availability form and delete: no calendar permission is needed; anyone may add a block, and only the owner may change or delete it (`has_permission`, `get_object`); a block is always saved for the current user |
| `views/helpers.py` | range, team members, all-day span, event payload helpers |

The page script lives in `calendar/static/calendar/js/calendar_view.js`.

`calendar.html` lays the page out as `lg:grid-cols-[minmax(0,1fr)_225px]`. The grid column uses the remaining width (`min-w-0`). The side panel is a fixed 225px.

## All-day row and assignees

`_multi_day_span()` (`views/helpers.py`) treats a range that crosses midnight
as one all-day bar. An end of exactly `00:00` belongs to the previous day.
FullCalendar's `end` is exclusive (`last_day + 1 day`). All-day events and
meetings (`is_all_day`) use `_all_day_fields()` so the popup shows the dates,
not an empty "All Day Event" end. A whole-day unavailability block (00:00 to
23:59) is drawn the same way. Creating unavailability on an earlier day is
refused. Any time today is allowed, including an end time that has already
passed.

`ActivityAssigneesView` is a read-only modal of everyone an activity is
assigned to. It only loads activities the user can already see on the calendar
(including the team scope). A missing activity closes the modal and reports
that the record does not exist. Short lists hide the search box; longer lists
use the standard search bar and user pills.

Team view still takes a user-picker **Team members** filter and a **status**
filter. Filtered members' unavailability is included in that view.

Mark complete (`MarkCompletedView`) needs `can_change_activity` on the activity and no calendar or activity permission of its own. A refresh keeps the
detail URL and the menu section.

---

## Date and time format

`CalendarView` adds `display_formats` (`date`, `time`, `datetime`) to the context: the user's strftime patterns, with the company's as the fallback, resolved through `get_datetime_formatter()`. `calendar.html` passes them to `CALENDAR_CONFIG.formats`. `calendar_view.js` applies them with `calendarStrftime` for FullCalendar's day, week, month and year titles, the time axis (`slotLabelFormat`) and the event times (`eventTimeFormat`), and `calendarDateTimeText` for the event pop-ups when the server sent no ready-made string. A time pattern with no hour falls back to `%H:%M`, and the month title is the date pattern without its day.

## Team members picker

`TeamMembersForm.user_can_use(user)` opens the picker for anyone with `activity.view_activity` or `activity.view_own_activity`; the list it offers comes from `_team_members()` and is empty when the Team view adds nothing beyond Mine.

---

## Typical flows

1. User opens **Calendar** from the menu → week/month view loads activities whose datetimes fall in range.
2. User connects **Google** in settings → OAuth flow writes `GoogleCalendarConfig` → sync jobs create/update **`Activity.google_event_id`** rows on the activity app.
3. Mobile or SPA hits **`/calendar/`** API → serializers return JSON blocks consistent with web filters.

---

## Related documentation

- Activity model (events/tasks tied to Google IDs): [../activity/activity.md](../activity/activity.md)
- Dashboard home may embed calendar widgets: [../dashboard/dashboard.md](../dashboard/dashboard.md)
- Module version metadata: `horilla/contrib/calendar/__version__.py`
