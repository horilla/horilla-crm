"""
Utility functions for horilla_booking — slot availability calculation.
Slots are derived from the BookingPage's linked BusinessHour, not BookingAvailability.
"""

# Standard library imports
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone

# First party imports (Horilla)
from horilla.utils import timezone
from horilla.utils.choices import SHORT_TO_DAY_PREFIX, WEEK_ORDER


def _get_page_timezone(page):
    """
    Return the ZoneInfo the page's business hours should be interpreted in.

    Public booking requests are anonymous, so Django's active timezone is+
    always UTC (TimezoneMiddleware only activates a timezone for logged-in
    users). Business hours are set by the host in their own timezone, so we
    must resolve it from the host explicitly rather than from the request.
    """
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    tz_name = getattr(page.host, "time_zone", None) or "UTC"
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError):
        return ZoneInfo("UTC")


def _get_day_hours(bh, day_code):
    """
    Return (start_time, end_time) for a given day from a BusinessHour or ShiftHour.
    Returns (None, None) if the day is closed / not working.
    """
    bh_type = getattr(bh, "business_hour_type", None)

    if bh_type == "24_7":
        return time(0, 0), time(23, 59)

    if bh_type == "24_5":
        if day_code in ("sat", "sun"):
            return None, None
        return time(0, 0), time(23, 59)

    # "custom" BusinessHour or ShiftHour — both use normalized_week_day_codes + timing_type
    active_codes = set(bh.normalized_week_day_codes())
    if day_code not in active_codes:
        return None, None

    timing = getattr(bh, "timing_type", None) or "same"
    if timing == "same":
        return bh.default_start_time, bh.default_end_time

    # "different" — per-day fields
    prefix = SHORT_TO_DAY_PREFIX[day_code]
    start = getattr(bh, f"{prefix}_start", None)
    end = getattr(bh, f"{prefix}_end", None)
    if start == time(0, 0) and end == time(0, 0):
        start, end = None, None
    return start, end


def _normalize_week_days(raw):
    """Normalize a MultiSelectField value (list, tuple, or delimited string) to short day codes."""
    if isinstance(raw, (list, tuple)):
        return list(raw)
    if isinstance(raw, str) and raw.strip():
        return [p.strip() for p in raw.replace(",", " ").split() if p.strip()]
    return []


def _get_break_windows(schedule, day_code):
    """
    Return a list of (start_time, end_time) break windows for `day_code` on a
    ShiftHour (BusinessHour has no break fields, so it always yields none).
    """
    windows = []
    for slot in ("break1", "break2"):
        mode = getattr(schedule, f"{slot}_mode", "none")
        if mode == "none":
            continue

        week_days = _normalize_week_days(getattr(schedule, f"{slot}_week_days", None))
        if day_code not in week_days:
            continue

        if mode == "same":
            start = getattr(schedule, f"{slot}_default_start", None)
            end = getattr(schedule, f"{slot}_default_end", None)
        else:
            # "different" — per-day JSON: {"mon": ["13:00:00", "14:00:00"], ...}
            per_day = getattr(schedule, f"{slot}_per_day", None) or {}
            pair = per_day.get(day_code)
            if not pair or len(pair) != 2:
                continue
            start, end = pair
            if isinstance(start, str):
                start = datetime.strptime(start, "%H:%M:%S").time()
            if isinstance(end, str):
                end = datetime.strptime(end, "%H:%M:%S").time()

        if start and end and start < end:
            windows.append((start, end))

    return windows


def _is_holiday(bh, target_date: date) -> bool:
    """Return True if target_date falls within any holiday in the BusinessHour."""
    for holiday in bh.holidays.all():
        h_start = getattr(holiday, "start_date", None)
        h_end = getattr(holiday, "end_date", h_start)
        if h_start and h_end and h_start <= target_date <= h_end:
            return True
        if h_start and not h_end and h_start == target_date:
            return True
    return False


def _get_unavailability_for_users(users, target_date: date, tz) -> list:
    """
    Return (from_datetime, to_datetime) blocks from UserAvailability for
    all given users that overlap target_date.
    """
    try:
        from horilla.contrib.calendar.models import UserAvailability

        day_start = timezone.make_aware(datetime.combine(target_date, time(0, 0)), tz)
        day_end = timezone.make_aware(
            datetime.combine(target_date, time(23, 59, 59)), tz
        )
        blocks = UserAvailability.objects.filter(
            user__in=users,
            from_datetime__lt=day_end,
            to_datetime__gt=day_start,
        ).values_list("from_datetime", "to_datetime")
        return list(blocks)
    except Exception:
        return []


def _blocking_statuses(page):
    """Booking statuses that use up a slot on `page`."""
    if getattr(page, "pending_blocks_slot", True):
        return ["pending", "confirmed"]
    return ["confirmed"]


def _is_round_robin(page):
    """True when each booking on `page` is taken by one free team member."""
    return getattr(page, "booking_mode", "single") == "round_robin"


def users_with_meeting_account(user_ids, provider) -> set:
    """
    Ids of the users, out of `user_ids`, who can create `provider` meetings:
    their account is connected and the company's meeting integration lets them
    use it. `provider` is "zoom", "google_meet" or "ms_teams".
    """
    user_ids = list(user_ids)
    if not user_ids or not provider:
        return set()
    try:
        from horilla.auth.models import User
        from horilla.contrib.calendar.models import GoogleCalendarConfig
        from horilla.contrib.meeting.models import (
            MeetingIntegrationSetting,
            MicrosoftTeamsOAuthConfig,
            UserMeetingConfig,
            ZoomOAuthConfig,
        )

        connected = set()
        if provider == "zoom":
            connected = set(
                ZoomOAuthConfig.objects.filter(
                    user_id__in=user_ids, token__has_key="access_token"
                ).values_list("user_id", flat=True)
            )
        elif provider == "google_meet":
            google = {
                cfg.user_id
                for cfg in GoogleCalendarConfig.objects.filter(user_id__in=user_ids)
                if cfg.is_connected()
            }
            enabled = set(
                UserMeetingConfig.objects.filter(
                    user_id__in=user_ids, provider="google_meet"
                ).values_list("user_id", flat=True)
            )
            connected = google & enabled
        elif provider == "ms_teams":
            connected = set(
                MicrosoftTeamsOAuthConfig.objects.filter(
                    user_id__in=user_ids, token__has_key="access_token"
                ).values_list("user_id", flat=True)
            )

        allowed = set()
        for user in User.objects.filter(pk__in=connected):
            company = getattr(user, "company", None)
            if company and MeetingIntegrationSetting.user_can_access(user, company):
                allowed.add(user.pk)
        return allowed
    except Exception:
        return set()


def page_needs_meeting_account(page) -> bool:
    """True when each meeting on `page` needs an online meeting link."""
    return bool(page.is_online and page.meeting_provider)


def _get_team_member_ids(page):
    """People who can take a One-to-One booking (the host if none are set)."""
    ids = list(page.participants.values_list("id", flat=True))
    return ids or [page.host_id]


def _day_bounds(target_date: date, tz):
    """Aware [start, end) datetimes covering `target_date` in `tz`."""
    start = timezone.make_aware(datetime.combine(target_date, time(0, 0)), tz)
    end = timezone.make_aware(
        datetime.combine(target_date + timedelta(days=1), time(0, 0)), tz
    )
    return start, end


def _load_team_data(page, range_start, range_end, exclude_booking=None) -> dict:
    """
    Load what is needed to count free team members for any slot inside the
    aware range [range_start, range_end): the member ids, each member's
    unavailability blocks and the page's active bookings. `exclude_booking`
    leaves one booking out, for rescheduling it.
    """
    member_ids = _get_team_member_ids(page)

    unavailable = {uid: [] for uid in member_ids}
    try:
        from horilla.contrib.calendar.models import UserAvailability

        blocks = UserAvailability.objects.filter(
            user_id__in=member_ids,
            from_datetime__lt=range_end,
            to_datetime__gt=range_start,
        ).values_list("user_id", "from_datetime", "to_datetime")
        for uid, start, end in blocks:
            unavailable[uid].append((start, end))
    except Exception:
        pass

    active = page.bookings.filter(
        status__in=_blocking_statuses(page),
        start_datetime__lt=range_end,
        end_datetime__gt=range_start,
    )
    if exclude_booking is not None:
        active = active.exclude(pk=exclude_booking.pk)
    bookings = list(
        active.values_list("start_datetime", "end_datetime", "assigned_to_id")
    )
    return {
        "members": member_ids,
        "unavailable": unavailable,
        "bookings": bookings,
        "at_cap": _members_at_daily_cap(page, member_ids, range_start, exclude_booking),
    }


def _members_at_daily_cap(page, member_ids, day_of, exclude_booking=None) -> set:
    """
    People who already have `max_per_day` bookings on the day of `day_of`.

    On a One-to-One page the daily limit counts each person's own bookings, so
    a day closes only when everyone has reached it.
    """
    if not page.max_per_day:
        return set()
    from django.db.models import Count

    tz = _get_page_timezone(page)
    day_start, day_end = _day_bounds(day_of.astimezone(tz).date(), tz)
    counts = page.bookings.filter(
        status__in=_blocking_statuses(page),
        start_datetime__gte=day_start,
        start_datetime__lt=day_end,
        assigned_to_id__in=member_ids,
    )
    if exclude_booking is not None:
        counts = counts.exclude(pk=exclude_booking.pk)
    return {
        row["assigned_to_id"]
        for row in counts.values("assigned_to_id").annotate(n=Count("id"))
        if row["n"] >= page.max_per_day
    }


def _free_members(data, slot_start, slot_end):
    """
    Return (free_ids, remaining, any_member_available) for one slot.

    - free_ids: members with no unavailability block, no assigned booking
      overlapping the slot, and who have not reached the daily limit.
    - remaining: how many more bookings the slot can take. Bookings with no
      assigned member (older bookings, manual assignment not done yet, or a
      member who left the team) each use up one unit of capacity.
    - any_member_available: False when every member is blocked by their own
      unavailability, so callers can tell "unavailable" from "fully booked".
    """
    members = set(data["members"])
    busy = set()
    unassigned = 0
    for b_start, b_end, assigned_id in data["bookings"]:
        if b_start < slot_end and b_end > slot_start:
            if assigned_id in members:
                busy.add(assigned_id)
            else:
                unassigned += 1

    free_ids = []
    any_member_available = False
    for uid in data["members"]:
        blocked = any(
            u_start < slot_end and u_end > slot_start
            for u_start, u_end in data["unavailable"].get(uid, [])
        )
        if blocked:
            continue
        any_member_available = True
        if uid not in busy and uid not in data.get("at_cap", ()):
            free_ids.append(uid)

    remaining = max(len(free_ids) - unassigned, 0)
    return free_ids, remaining, any_member_available


def get_free_members(page, slot_start, slot_end, exclude_booking=None) -> list:
    """
    Return the ids of team members free for the aware slot [slot_start, slot_end).

    Used when assigning a round-robin booking. Callers must also check
    `get_slot_capacity` because unassigned bookings use up capacity too.
    """
    data = _load_team_data(page, slot_start, slot_end, exclude_booking)
    return _free_members(data, slot_start, slot_end)[0]


def get_slot_capacity(page, slot_start, slot_end, exclude_booking=None) -> int:
    """How many more round-robin bookings the aware slot can take."""
    data = _load_team_data(page, slot_start, slot_end, exclude_booking)
    return _free_members(data, slot_start, slot_end)[1]


def pick_team_member(page, free_ids):
    """
    Choose which free team member takes a new round-robin booking.

    Returns None when the page assigns manually (a user with permission picks
    the member later) or when `free_ids` is empty. Otherwise `assignment_rule`
    decides:
    - least_booked: fewest bookings created in the last 30 days.
    - rotate: whoever was assigned longest ago (never-assigned members first).
    Ties are broken by who was assigned longest ago, then by the lower user id.
    """
    from django.db.models import Count, Max, Q

    if page.assignment_mode != "automatic" or not free_ids:
        return None

    since = timezone.now() - timedelta(days=30)
    rows = (
        page.bookings.filter(assigned_to_id__in=free_ids)
        .values("assigned_to_id")
        .annotate(
            last_assigned=Max("created_at"),
            recent=Count(
                "id", filter=Q(created_at__gte=since) & ~Q(status="cancelled")
            ),
        )
    )
    stats = {row["assigned_to_id"]: row for row in rows}
    oldest = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)

    def sort_key(uid):
        row = stats.get(uid)
        last = row["last_assigned"] if row else oldest
        recent = row["recent"] if row else 0
        if page.assignment_rule == "rotate":
            return (last, uid)
        return (recent, last, uid)

    return min(free_ids, key=sort_key)


def page_person_can_host_meeting(page, person) -> bool:
    """
    Whether `person` can create the page's online meetings (always true for a
    page that is not online).
    """
    if not page_needs_meeting_account(page):
        return True
    return person.pk in users_with_meeting_account([person.pk], page.meeting_provider)


def meeting_account_problem(booking):
    """
    Why `booking` cannot get its online meeting link, or "" when it can.

    The link is made with the assigned person's account (the page host's when
    nobody is assigned), so that person must have connected the page's provider.
    """
    page = booking.booking_page
    if not page_needs_meeting_account(page):
        return ""
    person = booking.assigned_to or page.host
    if person.pk in users_with_meeting_account([person.pk], page.meeting_provider):
        return ""
    provider = dict(page._meta.get_field("meeting_provider").choices).get(
        page.meeting_provider, page.meeting_provider
    )
    return f"{person.get_full_name() or person.username} has not connected {provider}."


def user_can_confirm_booking(user, booking) -> bool:
    """
    Whether `user` may confirm or reject a pending booking.

    Superusers and the page host (the page's admin) always can. When the page
    lets the assigned member confirm, that member can too.
    """
    page = booking.booking_page
    if user.is_superuser or user.pk == page.host_id:
        return True
    return page.confirmed_by == "assigned_member" and user.pk == booking.assigned_to_id


def can_confirm_booking_slot(booking, reactivating=False) -> bool:
    """
    Whether a booking can be set to pending or confirmed without double-booking.

    A pending booking that blocks its slot already holds it, so confirming it
    is always fine. Otherwise (pending bookings that do not block, or a
    cancelled booking being brought back with `reactivating`) the slot is
    checked again, because other bookings may have taken it since.
    """
    page = booking.booking_page
    if page.pending_blocks_slot and not reactivating:
        return True

    others = page.bookings.filter(
        status__in=_blocking_statuses(page),
        start_datetime__lt=booking.end_datetime,
        end_datetime__gt=booking.start_datetime,
    ).exclude(pk=booking.pk)
    if not _is_round_robin(page):
        return not others.exists()

    start, end = booking.start_datetime, booking.end_datetime
    if get_slot_capacity(page, start, end, exclude_booking=booking) <= 0:
        return False
    if booking.assigned_to_id:
        return booking.assigned_to_id in get_free_members(
            page, start, end, exclude_booking=booking
        )
    return True


def ensure_meeting_url(booking, request=None) -> str:
    """
    Create the online meeting link for `booking` if it needs one and has none.

    The link is created with the assigned person's connected account (the page
    host's when nobody is assigned). Returns the link ("" when the page is not
    online or the account could not create one) and saves it on the booking.
    """
    import logging

    page = booking.booking_page
    if booking.meeting_url or not (page.is_online and page.meeting_provider):
        return booking.meeting_url

    logger = logging.getLogger(__name__)
    try:
        from horilla.contrib.activity.views.create_view.meeting_helpers import (
            generate_meeting_url,
        )
    except Exception:
        logger.exception("Meeting helpers unavailable for booking pk=%s", booking.pk)
        return ""

    class _BookingAdapter:
        """Thin adapter so generate_meeting_url sees the fields it expects."""

        title = page.title
        start_datetime = booking.start_datetime
        end_datetime = booking.end_datetime

    class _FakeView:
        pass

    view = _FakeView()
    view.request = request

    # The meeting is created with the assigned person's own account, or the
    # page host's when nobody is assigned. There is no fallback to another
    # account, so the owner of the meeting is who the booking is with.
    host = booking.assigned_to or page.host
    try:
        url = generate_meeting_url(view, page.meeting_provider, host, _BookingAdapter())
    except Exception:
        logger.exception("Failed to generate meeting URL for booking pk=%s", booking.pk)
        return ""
    if url:
        booking.meeting_url = url
        booking.save(update_fields=["meeting_url"])
        return url
    return ""


def get_available_slots(page, target_date: date, exclude_booking=None) -> list[time]:
    """
    Return a list of available start-time slots for `target_date` on `page`.
    `exclude_booking` leaves one booking out, for rescheduling it.

    Rules (in order):
    1. target_date must be within page.booking_window days from today.
    2. BookingPage must have a linked BusinessHour.
    3. The weekday must be a working day in that BusinessHour (not closed, not a holiday).
    4. Slots are generated from day start_time to end_time in steps of
       (duration + buffer_after) minutes.
    5. Slots earlier than now + advance_notice minutes are skipped.
    6. Slots that overlap existing confirmed/pending bookings are skipped.
    7. If max_per_day is set, only that many slots are returned.
    """
    today = timezone.localdate()
    now = timezone.now()
    max_date = today + timedelta(days=page.booking_window)

    if target_date < today or target_date > max_date:
        return []

    # Prefer shift_hour for slot times; fall back to business_hour
    schedule = page.shift_hour or page.business_hour
    if not schedule:
        return []

    # Holiday check only applies to BusinessHour (ShiftHour has no holidays)
    bh = page.business_hour
    if bh and _is_holiday(bh, target_date):
        return []

    day_code = WEEK_ORDER[target_date.weekday()]
    start_time, end_time = _get_day_hours(schedule, day_code)
    if start_time is None or end_time is None:
        return []

    break_windows = _get_break_windows(schedule, day_code)

    step_minutes = page.duration + page.buffer_after
    if step_minutes <= 0:
        step_minutes = page.duration or 30

    # Existing bookings that day (pending or confirmed)
    active_today = page.bookings.filter(
        start_datetime__date=target_date,
        status__in=_blocking_statuses(page),
    )
    if exclude_booking is not None:
        active_today = active_today.exclude(pk=exclude_booking.pk)
    existing = list(active_today.values_list("start_datetime", "end_datetime"))

    # Group pages: if max_per_day is reached for the page, hide the entire date.
    # One-to-One pages count it for each person instead (see _free_members).
    if (
        page.max_per_day
        and not _is_round_robin(page)
        and len(existing) >= page.max_per_day
    ):
        return []

    advance_cutoff = now + timedelta(minutes=page.advance_notice)
    tz = _get_page_timezone(page)

    round_robin = _is_round_robin(page)
    if round_robin:
        # Availability is counted per team member instead of for the host
        team_data = _load_team_data(
            page, *_day_bounds(target_date, tz), exclude_booking=exclude_booking
        )
        host_unavailable = []
    else:
        # Collect host + all participants, then fetch their combined unavailability
        all_users = [page.host_id] + list(
            page.participants.values_list("id", flat=True)
        )
        host_unavailable = _get_unavailability_for_users(all_users, target_date, tz)

    slots = []
    current = datetime.combine(target_date, start_time)
    end_boundary = datetime.combine(target_date, end_time)

    while True:
        slot_end = current + timedelta(minutes=page.duration)
        if slot_end > end_boundary:
            break

        current_aware = timezone.make_aware(current, tz)
        slot_end_aware = timezone.make_aware(slot_end, tz)

        # Skip if too soon
        if current_aware < advance_cutoff:
            current += timedelta(minutes=step_minutes)
            continue

        # Skip if overlaps existing booking (round-robin: if no member is left)
        if round_robin:
            overlaps = _free_members(team_data, current_aware, slot_end_aware)[1] <= 0
        else:
            overlaps = any(
                current_aware < bend and slot_end_aware > bstart
                for bstart, bend in existing
            )

        # Skip if host marked themselves unavailable during this slot
        host_blocked = any(
            current_aware < u_end and slot_end_aware > u_start
            for u_start, u_end in host_unavailable
        )

        # Skip if the slot overlaps a configured break window
        on_break = any(
            current.time() < b_end and slot_end.time() > b_start
            for b_start, b_end in break_windows
        )

        if not overlaps and not host_blocked and not on_break:
            slots.append(current.time())

        current += timedelta(minutes=step_minutes)

    return slots


def _get_all_slots_aware(page, target_date: date) -> dict:
    """
    Like `get_all_slots`, but returns aware datetimes (in the page's host
    timezone) instead of "HH:MM" strings, keyed the same way.
    """
    today = timezone.localdate()
    now = timezone.now()
    max_date = today + timedelta(days=page.booking_window)

    if target_date < today or target_date > max_date:
        return {"available": [], "booked": [], "unavailable": []}

    schedule = page.shift_hour or page.business_hour
    if not schedule:
        return {"available": [], "booked": [], "unavailable": []}

    bh = page.business_hour
    if bh and _is_holiday(bh, target_date):
        return {"available": [], "booked": [], "unavailable": []}

    day_code = WEEK_ORDER[target_date.weekday()]
    start_time, end_time = _get_day_hours(schedule, day_code)
    if start_time is None or end_time is None:
        return {"available": [], "booked": [], "unavailable": []}

    break_windows = _get_break_windows(schedule, day_code)

    step_minutes = page.duration + page.buffer_after
    if step_minutes <= 0:
        step_minutes = page.duration or 30

    existing = list(
        page.bookings.filter(
            start_datetime__date=target_date,
            status__in=_blocking_statuses(page),
        ).values_list("start_datetime", "end_datetime")
    )

    advance_cutoff = now + timedelta(minutes=page.advance_notice)
    tz = _get_page_timezone(page)

    round_robin = _is_round_robin(page)
    if round_robin:
        team_data = _load_team_data(page, *_day_bounds(target_date, tz))
        host_unavailable = []
    else:
        all_users = [page.host_id] + list(
            page.participants.values_list("id", flat=True)
        )
        host_unavailable = _get_unavailability_for_users(all_users, target_date, tz)

    available = []
    booked = []
    unavailable = []
    current = datetime.combine(target_date, start_time)
    end_boundary = datetime.combine(target_date, end_time)

    while True:
        slot_end = current + timedelta(minutes=page.duration)
        if slot_end > end_boundary:
            break

        current_aware = timezone.make_aware(current, tz)
        slot_end_aware = timezone.make_aware(slot_end, tz)

        if current_aware < advance_cutoff:
            current += timedelta(minutes=step_minutes)
            continue

        on_break = any(
            current.time() < b_end and slot_end.time() > b_start
            for b_start, b_end in break_windows
        )
        if on_break:
            current += timedelta(minutes=step_minutes)
            continue

        if round_robin:
            _, remaining, any_member_available = _free_members(
                team_data, current_aware, slot_end_aware
            )
            if remaining > 0:
                available.append(current_aware)
            elif any_member_available:
                booked.append(current_aware)
            else:
                unavailable.append(current_aware)
            current += timedelta(minutes=step_minutes)
            continue

        host_blocked = any(
            current_aware < u_end and slot_end_aware > u_start
            for u_start, u_end in host_unavailable
        )

        if host_blocked:
            unavailable.append(current_aware)
        else:
            # A slot is "booked" when an existing booking starts within this slot's window
            overlaps = any(
                current_aware <= bstart < slot_end_aware for bstart, bend in existing
            )
            if overlaps:
                booked.append(current_aware)
            else:
                available.append(current_aware)

        current += timedelta(minutes=step_minutes)

    # Group pages: once the page's daily limit is reached, nothing is open
    if page.max_per_day and not round_robin and len(existing) >= page.max_per_day:
        booked = sorted(booked + available)
        available = []

    return {"available": available, "booked": booked, "unavailable": unavailable}


def get_all_slots(page, target_date: date) -> dict:
    """
    Return all time slots for target_date split into 'available' and 'booked' lists.
    Booked slots are those that overlap an existing pending/confirmed booking.
    Slots blocked by host/participant unavailability are returned as 'unavailable'.
    Slots blocked by advance_notice or breaks are excluded entirely.

    Times are "HH:MM" strings in the page host's timezone. Use
    `get_all_slots_for_tz` when slots need to be shown in a different
    (e.g. booker-selected) timezone.
    """
    data = _get_all_slots_aware(page, target_date)
    return {
        "available": [dt.strftime("%H:%M") for dt in data["available"]],
        "booked": [dt.strftime("%H:%M") for dt in data["booked"]],
        "unavailable": [dt.strftime("%H:%M") for dt in data["unavailable"]],
    }


def get_all_slots_for_tz(page, target_date: date, booker_tz) -> dict:
    """
    Same as `get_all_slots`, but times are converted into `booker_tz` and
    re-bucketed onto `target_date` as seen in that timezone.

    Because a timezone shift can push a slot onto the previous or next
    calendar day, slots are computed for the day before/of/after
    `target_date` (in the host timezone) and then filtered down to whichever
    of those land on `target_date` once converted to `booker_tz`.
    """
    available = []
    booked = []
    unavailable = []
    for offset in (-1, 0, 1):
        data = _get_all_slots_aware(page, target_date + timedelta(days=offset))
        for dt in data["available"]:
            local_dt = dt.astimezone(booker_tz)
            if local_dt.date() == target_date:
                available.append(local_dt.strftime("%H:%M"))
        for dt in data["booked"]:
            local_dt = dt.astimezone(booker_tz)
            if local_dt.date() == target_date:
                booked.append(local_dt.strftime("%H:%M"))
        for dt in data["unavailable"]:
            local_dt = dt.astimezone(booker_tz)
            if local_dt.date() == target_date:
                unavailable.append(local_dt.strftime("%H:%M"))

    available.sort()
    booked.sort()
    unavailable.sort()
    return {"available": available, "booked": booked, "unavailable": unavailable}


def get_available_dates(page, year: int, month: int) -> list[date]:
    """Return dates in (year, month) that have at least one available slot."""
    import calendar as _cal

    today = timezone.localdate()
    max_date = today + timedelta(days=page.booking_window)

    result = []
    _, days_in_month = _cal.monthrange(year, month)
    for day in range(1, days_in_month + 1):
        d = date(year, month, day)
        if d < today or d > max_date:
            continue
        if get_available_slots(page, d):
            result.append(d)
    return result
