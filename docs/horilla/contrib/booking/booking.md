# Booking App

The `booking` app provides a public-facing, multi-step scheduling system. Visitors book meetings via a
shareable URL without logging in. Hosts manage their booking pages and incoming bookings from within
the CRM.

---

## App Configuration

```python
# booking/apps.py
class BookingConfig(AppLauncher):
    name              = "booking"
    verbose_name      = _("Booking")
    url_prefix        = "booking/"
    url_module        = "booking.urls"
    url_namespace     = "booking"
    auto_import_modules = ["registration", "signals", "menu"]
    celery_schedule_module   = "celery_schedules"
    celery_schedule_variable = "HORILLA_BEAT_SCHEDULE"
```

---

## Models

### `BookingPage`

A public booking calendar owned by a host user.

| Field | Type | Notes |
|---|---|---|
| `slug` | `SlugField` | Unique URL identifier — used in `/book/<slug>/` |
| `title` | `CharField` | Display name shown on the booking page |
| `description` | `TextField` | Optional details shown to visitors |
| `host` | FK → `AUTH_USER_MODEL` | Owner; also the `OWNER_FIELDS` entry |
| `participants` | M2M → `AUTH_USER_MODEL` | Added to every meeting created from this page |
| `business_hour` | FK → `core.BusinessHour` | Governs available weekdays and hours |
| `shift_hour` | FK → `core.ShiftHour` | Alternative to `business_hour` for shift-based schedules |
| `duration` | `PositiveIntegerField` | Slot length in minutes (default 30) |
| `buffer_before` / `buffer_after` | `PositiveIntegerField` | Gap before/after each slot in minutes |
| `advance_notice` | `PositiveIntegerField` | Minimum minutes before a slot can be booked (default 60) |
| `booking_window` | `PositiveIntegerField` | Days into the future visitors may book (default 30) |
| `max_per_day` | `PositiveIntegerField` | Daily booking cap; `NULL` = unlimited |
| `is_online` | `BooleanField` | Enables meeting provider selection |
| `meeting_provider` | `CharField` | `zoom`, `google_meet`, or `ms_teams` |
| `location` | `CharField` | Physical address for in-person meetings |
| `questions` | `JSONField` | Custom questions asked at step 3 of the booking form |
| `reminder_hours` | `PositiveIntegerField` | Hours before meeting to send reminder; `NULL` = disabled |
| `allow_reschedule` | `BooleanField` | Enables public reschedule link (default `True`) |
| `reschedule_cutoff_days` | `PositiveIntegerField` | Prevent reschedule within X days of meeting (default 1) |
| `allow_cancel` | `BooleanField` | Enables public cancel link (default `True`) |
| `cancel_cutoff_days` | `PositiveIntegerField` | Prevent cancellation within X days of meeting (default 1) |
| `primary_color` | `CharField` | Hex brand color injected as CSS variable `--brand` (default `#e54f38`) |
| `confirmation_mail_template` | FK → `mail.HorillaMailTemplate` | Overrides default confirmation email |
| `cancellation_mail_template` | FK → `mail.HorillaMailTemplate` | Overrides default cancellation email |
| `reschedule_mail_template` | FK → `mail.HorillaMailTemplate` | Overrides default reschedule email |

`OWNER_FIELDS = ["host"]` — row-level access is scoped to the host.

### `Booking`

An individual booking submitted by a visitor.

| Field | Type | Notes |
|---|---|---|
| `booking_page` | FK → `BookingPage` | Parent page |
| `booker_name` | `CharField` | Visitor's name |
| `booker_email` | `EmailField` | Visitor's email |
| `start_datetime` | `DateTimeField` | Meeting start (timezone-aware) |
| `end_datetime` | `DateTimeField` | Meeting end (timezone-aware) |
| `status` | `CharField` | `pending`, `confirmed`, `cancelled`, `completed`, `no_show` |
| `answers` | `JSONField` | Responses to custom questions |
| `meeting_url` | `URLField` | Video conference join link |
| `cancellation_token` | `UUIDField` | Unguessable token used in cancel/reschedule links |
| `cancellation_reason` | `TextField` | Optional reason supplied when cancelling |
| `booker_timezone` | `CharField` | IANA timezone name detected from the visitor's browser (used in reminder/confirmation email formatting) |
| `activity` | OneToOne → `activity.Activity` | Meeting activity created on booking confirmation |

Database indexes are on `(booking_page, start_datetime)`, `booker_email`, and `status`.

---

## Slot Availability (`booking/utils.py`)

`get_available_slots(page, target_date)` returns a list of available `time` objects.

**Rules applied in order:**

1. `target_date` must be within `page.booking_window` days from today.
2. Page must have a linked `BusinessHour` or `ShiftHour`.
3. Weekday must be a working day (not closed, not a holiday).
4. Slots are generated from day `start_time` to `end_time` in steps of `duration + buffer_after` minutes.
5. Slots earlier than `now + advance_notice` minutes are skipped.
6. Slots overlapping existing `pending` or `confirmed` bookings are skipped.
7. If `max_per_day` is set, at most that many slots are returned.

`_get_day_hours(bh, day_code)` resolves working hours from either a `BusinessHour` (supporting
`24_7`, `24_5`, and `custom` types with same/different timing) or a `ShiftHour`.

For `ShiftHour`, `_get_break_windows` excludes the configured **break1** / **break2**
intervals so public slots do not fall inside breaks.

List columns may expose a **Join** link via `meeting_link_col` /
`partials/meeting_join_link.html` when a booking has a meeting URL (also synced onto
the related Activity when applicable).

---

## Public Booking Form (`booking/templates/public/booking_form.html`)

A standalone, login-free, three-step form rendered for visitors.

### Steps

| Step | Label | Content |
|---|---|---|
| 1 | Select Date | Horizontal date-strip carousel |
| 2 | Select Time | Grid of available time slots fetched via `AvailableSlotView` |
| 3 | Your Details | Name, email, and any custom questions |

### Date Strip (`renderDateStrip`)

The date carousel shows 6 date cards at a time. Navigation arrows shift the window forward or
backward through the current month. The month header updates as the window moves.
Date-strip navigation keeps the selected day in range when paging across month boundaries.

**Date display** — each card renders the weekday abbreviation, day number, and month abbreviation
using values read directly from the JavaScript `Date` object:

```js
card.innerHTML =
    `<div class="dc-day">${WEEKDAY_SHORT[d.getDay()]}</div>` +
    `<div class="dc-num">${d.getDate()}</div>` +
    `<div class="dc-mon">${MONTH_NAMES[d.getMonth()].slice(0,3)}</div>`;
```

`d.getDate()` and `d.getMonth()` are used rather than the raw loop index. This is important because
JavaScript's `Date` constructor automatically overflows day values beyond the end of the month (e.g.
`new Date(2026, 4, 32)` resolves to June 1). Using the loop index directly would display invalid
dates such as "May 32" at the end of a month. Reading back from the `Date` object always shows the
correct, real date.

### Slot Loading

When a date card is clicked, `loadSlots(iso)` sends a `fetch` request to `AvailableSlotView`
(`/book/<slug>/slots/?date=YYYY-MM-DD`) and renders the returned slots as clickable time buttons.
Slots are filtered server-side using `get_available_slots`.

### Timezone

The visitor's timezone is detected automatically via `Intl.DateTimeFormat` and sent to the server
with each slot request. The server converts it to the page host's company timezone for slot
calculation.

### Embedding, blocked slots, and reschedule

`PublicBookingView`, `PublicBookingConfirmedView`, and the cancel and reschedule views are
`xframe_options_exempt`, so a public page can sit in an iframe on another site. Their POSTs skip
the CSRF token: a cross-site frame does not send the CSRF cookie. `AvailableSlotView` sends
`Access-Control-Allow-Origin: *` (the slot list is public and read-only).

Dates and slots the host cannot take are shown, not hidden. A date is `unavailable` when the host
or a participant is blocked that day, and `booked` when the day is full. Host-unavailable slots
come back as `unavailable`. The card title is the reason.

Reschedule renders `booking_form.html` in reschedule mode (the same date grid, timezone picker, and
slots). `booking_reschedule.html` is only the "Rescheduling Unavailable" page. The chosen time is
read in the booker's timezone, checked in the host timezone, and stored on `booker_timezone`. Cancel
and reschedule pages show that local time.

Spam limits on the booking POST: a hidden honeypot field, 5 attempts per page and IP per hour
(`BOOKING_RATE_LIMIT`), and at most 2 upcoming pending or confirmed bookings per email per page
(`BOOKING_MAX_ACTIVE_PER_EMAIL`; `0` turns the cap off). A reschedule does not count toward the cap.

---

## Views (`booking/views/`)

`booking/views.py` has been refactored into a package. The monolithic file is replaced by three
focused modules; `booking/views/__init__.py` re-exports every class so existing `urls.py` imports
are unchanged.

| Module | Responsibility |
|---|---|
| `booking/views/booking_page.py` | BookingPage CRUD, availability settings, embed, toggle helpers |
| `booking/views/booking_list.py` | Booking list, detail modal, status updates, My Bookings. My Bookings (menu entry `perm = []`, navbar, list and detail modal) needs no booking permission and lists only bookings the user is involved in. A booking is editable by a user with `change_booking` or by the person it is assigned to (`assigned_to`); `change_own_booking` no longer applies, and `BookingPage` no longer declares `OWNER_FIELDS` |
| `booking/views/public.py` | Public slot picker, booking form, cancel, reschedule |

The `__init__.py` aggregates all view classes into a flat `__all__` list and re-exports them:

```python
# booking/views/__init__.py
from booking.views.booking_page import (
    GoToWorkingHoursView, BookingSettingsView, BookingPageNavView,
    BookingPageListView, BookingPageCreateView, BookingToggleLocationView,
    BookingPageDeleteView, BookingToggleRescheduleCutoffView,
    BookingToggleCancelCutoffView, BookingAvailabilityView, BookingEmbedView,
)
from booking.views.booking_list import (
    BookingPageDetailView, BookingListNavView, BookingListView,
    MyBookingsView, MyBookingsNavView, MyBookingsListView,
    BookingStatusUpdateView, BookingDetailModalView,
)
from booking.views.public import (
    AvailableSlotView, PublicBookingView,
    PublicBookingCancelView, PublicBookingRescheduleView,
)
```

### Inline status change

`Booking.status_col()` renders `partials/booking_status_col.html`, a status dropdown used in the booking list, My Bookings and the booking detail modal (the old `get_status_url()`, the Change Status actions and `settings/booking_status_form.html` were removed). The select posts to `booking:booking_status` on change.

`BookingStatusUpdateView` is POST-only and needs `booking.change_booking`:

- An unknown status shows "Invalid status." and reloads.
- Choosing `cancelled` on a booking that is not yet cancelled first returns `partials/booking_cancel_reason_form.html` into `#modalBox` (a **Cancellation Reason** textarea). Submitting it (`reason` in the POST) saves `status` and `cancellation_reason`, closes the modal, reloads the list and refreshes the detail modal if it is open.
- Any other change saves `status` and returns the refreshed dropdown. The list is reloaded only when the change was made from the detail modal (`in_detail=1`).
- The success message reads "Status changed from <old> to <new>." using the status labels.
- When the status changes to `confirmed` or `cancelled`, `send_status_change_email` runs in a background thread.

`status_col` is excluded from column sorting in `BookingListView`.

**Styling of the status dropdown (changed in v1.20.0, commit `be0ee34e5`).** The dropdown had no sizing of its own: it came out at the wrong height and width in the list and looked oversized in the detail modal. `partials/booking_status_col.html` now starts with a `<style>` block and both wrappers (the read-only `<div>` and the editable `<form>`) carry the class `booking-status-wrap`:

| Where | Rule |
|-------|------|
| everywhere | `.booking-status-wrap { width: 100%; min-width: 130px; }`; the select2 container is `display: block; width: 100%`; the select2 box is 32px high with `font-size: 0.8rem`, 6px radius, rendered text `line-height: 30px`, weight 500 and 10px inline-start padding, arrow `top: 3px` |
| inside the detail modal (`#detailModalBox .booking-status-wrap`) | a compact 26px box (`line-height` and arrow height 24px, `font-size: 0.75rem`) with `margin-top` and `margin-bottom` of `-6px` so it fits a detail row |

All select2 rules use `!important` to beat the library's own styles. Behaviour (the POST to `booking:booking_status`, `in_detail` value, read-only variant with `disabled aria-disabled="true"`) is unchanged.

**Cancel form checkbox.** In `partials/booking_cancel_reason_form.html` the `send_reason` checkbox ("Include this reason in the email to the customer", checked by default) now uses the standard checkbox classes `w-4 h-4 text-primary-600 bg-gray-100 border-gray-300 rounded focus:ring-primary-600 cursor-pointer shrink-0` instead of `rounded border-dark-50`. Its value is read by `BookingStatusUpdateView`: `include_reason = request.POST.get("send_reason") == "on"`, so an unchecked box keeps the reason out of the cancellation email (`send_status_change_email(booking, "cancelled", include_reason=...)`, run in a background thread together with the cancel and reschedule links).

---

## URL Patterns (`booking/urls.py`, `app_name = "booking"`)

### Authenticated (Host) Views

| URL | Name | View | Module |
|---|---|---|---|
| `booking/booking-settings/` | `booking_settings` | `BookingSettingsView` | `booking_page` |
| `booking/goto-working-hours/` | `goto_working_hours` | `GoToWorkingHoursView` | `booking_page` |
| `booking/booking-page-nav/` | `booking_page_nav` | `BookingPageNavView` | `booking_page` |
| `booking/booking-page-list/` | `booking_page_list` | `BookingPageListView` | `booking_page` |
| `booking/booking-page-create/` | `booking_page_create` | `BookingPageCreateView` | `booking_page` |
| `booking/booking-page-edit/<int:pk>/` | `booking_page_edit` | `BookingPageCreateView` | `booking_page` |
| `booking/booking-page-delete/<int:pk>/` | `booking_page_delete` | `BookingPageDeleteView` | `booking_page` |
| `booking/booking-toggle-location/` | `toggle_location_field` | `BookingToggleLocationView` | `booking_page` |
| `booking/booking-toggle-reschedule-cutoff/` | `toggle_reschedule_cutoff` | `BookingToggleRescheduleCutoffView` | `booking_page` |
| `booking/booking-toggle-cancel-cutoff/` | `toggle_cancel_cutoff` | `BookingToggleCancelCutoffView` | `booking_page` |
| `booking/booking-availability/<int:pk>/` | `booking_availability` | `BookingAvailabilityView` | `booking_page` |
| `booking/booking-embed/<int:pk>/` | `booking_embed` | `BookingEmbedView` | `booking_page` |
| `booking/booking-page-detail/<int:pk>/` | `booking_page_detail` | `BookingPageDetailView` | `booking_list` |
| `booking/booking-list-nav/<int:pk>/` | `booking_list_nav` | `BookingListNavView` | `booking_list` |
| `booking/booking-list/<int:pk>/` | `booking_list` | `BookingListView` | `booking_list` |
| `booking/my-bookings/` | `my_bookings` | `MyBookingsView` | `booking_list` |
| `booking/my-bookings/nav/` | `my_bookings_nav` | `MyBookingsNavView` | `booking_list` |
| `booking/my-bookings/list/` | `my_bookings_list` | `MyBookingsListView` | `booking_list` |
| `booking/booking-status/<int:pk>/` | `booking_status` | `BookingStatusUpdateView` (POST, inline status) | `booking_list` |
| `booking/booking-detail-modal/<int:pk>/` | `booking_detail_modal` | `BookingDetailModalView` | `booking_list` |

### Public (No Login) Views

| URL | Name | View | Module |
|---|---|---|---|
| `booking/book/<slug:slug>/` | `public_booking` | `PublicBookingView` | `public` |
| `booking/book/<slug:slug>/slots/` | `available_slots` | `AvailableSlotView` | `public` |
| `booking/book/cancel/<uuid:token>/` | `booking_cancel` | `PublicBookingCancelView` | `public` |
| `booking/book/reschedule/<uuid:token>/` | `booking_reschedule` | `PublicBookingRescheduleView` | `public` |

---

## Signal

```python
# booking/signals.py
from django.dispatch import Signal

booking_submitted = Signal()
```

Fired by `PublicBookingView` after the `Booking` record is saved. When the page is online with a meeting provider, the view calls `generate_meeting_url()` from `horilla.contrib.meeting.views` (via a thin adapter) and persists `booking.meeting_url` before the signal fires.

**Keyword arguments:**

| Argument | Type | Description |
|---|---|---|
| `booker_name` | `str` | Full name entered by the visitor |
| `booker_email` | `str` | Email entered by the visitor |
| `booking_instance` | `Booking` | The newly created `Booking` object |
| `company` | `Company \| None` | Company derived from the `BookingPage` |

Receivers in `horilla_crm.leads` create a `Lead`, `Contact`, and `Activity` from this signal.

---

## Import conventions

Booking follows Horilla platform import shims (not raw Django URL/HTTP helpers):

| Use case | Import |
|---|---|
| Model URL helpers (`get_public_url`, `get_edit_url`, …) | `from horilla.urls import reverse` |
| Celery tasks (cancel/reschedule links in HTML) | `from horilla.urls import reverse_lazy` |
| Views | `from horilla.web import HttpResponse, HttpResponseRedirect, JsonResponse` |
| Template rendering / 404 | `from horilla.shortcuts import get_object_or_404, render` |

`BookingPage` and `Booking` URL helper methods call `reverse("booking:…")` at module level — no inline `django.urls` imports.

---

## Email Notifications (`booking/tasks.py`)

Three functions send transactional emails. All use `HorillaMailConfiguration` for SMTP routing
(falls back to `DEFAULT_FROM_EMAIL`).

When no `company` is on the booking, email templates use **`str(load_branding()["TITLE"])`** as the display name (from `settings.BRANDING_MODULE`, e.g. `horilla_crm.__branding__`), not a hardcoded product string.

Reminder and confirmation bodies format datetimes in the **booker's timezone** when `booker_timezone` is set (`ZoneInfo` with fallback to the server timezone). Cancel/reschedule links use `reverse_lazy("booking:booking_cancel", …)` and `reverse_lazy("booking:booking_reschedule", …)` with the booking's `cancellation_token`.

| Function | Trigger | Template override field |
|---|---|---|
| `send_booking_confirmation_email` | Booking created | `confirmation_mail_template` |
| `send_status_change_email` | Host updates status | `cancellation_mail_template` / `reschedule_mail_template` |
| `send_booking_reminders` (Celery task) | Every 15 minutes via Beat | — |

### Reminder Celery Task

```python
# booking/celery_schedules.py
HORILLA_BEAT_SCHEDULE = {
    "send-booking-reminders-every-15min": {
        "task": "booking.tasks.send_booking_reminders",
        "schedule": timedelta(minutes=15),
    },
}
```

The task finds bookings whose `reminder_at` (`start_datetime - reminder_hours`) falls within the
current 15-minute window and sends an HTML reminder email to the booker.

---

## Booking page form

`BookingPageForm` lists **Title** first, before Shift Hours, in both `Meta.fields` and the first section of `SECTIONS`. The Meeting Provider field swapped in by `partials/location_field.html` when Online Meeting is toggled uses the shared select2 style (placeholder "Select Meeting Provider", clear button, blank option hidden from the list) with an info icon "Required when Online Meeting is enabled." instead of an asterisk.

---

## `BookingPage` Helper Methods

| Method | Returns |
|---|---|
| `get_public_url(request=None)` | Absolute or relative URL of the public booking form |
| `get_edit_url()` | URL for `booking_page_edit` |
| `get_delete_url()` | URL for `booking_page_delete` |
| `get_availability_url()` | URL for `booking_availability` |
| `get_embed_url()` | URL for `booking_embed` |
| `get_detail_url()` | URL for `booking_page_detail` |

---

## Template Tag Builtins

`static`, `i18n`, and `horilla_tags` are registered as Django template **builtins** in [`horilla/settings/base.py`](../../horilla/settings/base.md#-template-builtins). Booking templates do not need explicit `{% load static %}`, `{% load i18n %}`, or `{% load horilla_tags %}`.

---

## Settings empty state (`booking_pages.html`)

When the active company has no **Business Hours** configured, the booking settings page shows a gate instead of the list shell:

```django
{% include "components/empty_state.html" with
    image="assets/img/activate-company.svg"
    message=empty_state_message
    spacer=True
    action_url=working_hours_url
    action_label=empty_state_action_label %}
```

Context is built in the template with `{% trans %}`; `working_hours_url` comes from the view. See [empty-state partials](../../../templates/components/empty_state.md).

---

## Related documentation

- Shared empty-state partials: [../../../templates/components/empty_state.md](../../../templates/components/empty_state.md)
- Template builtins: [../../horilla/settings/base.md](../../horilla/settings/base.md#-template-builtins)
