"""
Named date-range presets shared by the dashboard and history date filters.

``date_range`` request values are one of: ``all`` (no filter), ``custom``
(explicit ``date_from``/``date_to``) or a preset key from ``DATE_RANGE_KEYS``.
"""

from datetime import timedelta

from horilla.utils.translation import gettext_lazy as _

# Preset key -> (plain label, "created" label), in display order. Keys are what
# travels in ``?date_range=``; labels are only presentation.
_PRESETS = {
    "today": (_("Today"), _("Created Today")),
    "yesterday": (_("Yesterday"), _("Created Yesterday")),
    "this_week": (_("This Week"), _("Created This Week")),
    "this_month": (_("This Month"), _("Created This Month")),
}

DATE_RANGE_KEYS = list(_PRESETS)


def get_date_range_choices(created=False, keys=None):
    """Build the ``(key, label)`` options for the date-range dropdown.

    ``created=True`` gives "Created Today" style labels (for lists of records);
    the default gives plain "Today" labels (e.g. history). ``keys`` limits and
    orders the presets shown. Pass the result to the dropdown as
    ``date_range_choices``.
    """
    index = 1 if created else 0
    return [
        (key, _PRESETS[key][index])
        for key in (keys if keys is not None else DATE_RANGE_KEYS)
        if key in _PRESETS
    ]


def get_preset_date_bounds(date_range, today, user=None):
    """Return the inclusive ``(start, end)`` dates for a preset key.

    ``today`` is the current date in the timezone the data is shown in.
    The week and the month come from the date formatter's ``period_bounds``:
    Gregorian with weeks starting on Monday, unless a calendar extension
    (e.g. Jalali) changes them for ``user``. Returns ``(None, None)`` for an
    unknown key.
    """
    key = str(date_range)
    if key == "today":
        return today, today
    if key == "yesterday":
        yesterday = today - timedelta(days=1)
        return yesterday, yesterday
    if key in ("this_week", "this_month"):
        # Imported here: the formatter's app may import this module.
        from horilla.extension.formatting import get_datetime_formatter

        period = key.removeprefix("this_")
        return get_datetime_formatter().period_bounds(period, today, user=user)
    return None, None


def format_calendar_date(day, fmt):
    """Format ``day`` in the calendar the request's user reads dates in."""
    # Imported here: these apps may import this module.
    from horilla.contrib.utils.middlewares import get_current_request
    from horilla.extension.formatting import get_datetime_formatter

    user = getattr(get_current_request(), "user", None)
    return get_datetime_formatter().format_date(day, fmt, user=user)


def get_calendar_period(period, day, shift=0, user=None):
    """Return the inclusive ``(start, end)`` dates of a calendar period.

    It is the ``"week"``, ``"month"``, ``"quarter"`` or ``"year"`` that contains
    ``day``, moved by ``shift`` periods (-1 is the previous one, 1 the next), in
    the calendar the user reads dates in (see ``DateTimeFormatter.period_bounds``).
    """
    # Imported here: the formatter's app may import this module.
    from horilla.extension.formatting import get_datetime_formatter

    formatter = get_datetime_formatter()
    start, end = formatter.period_bounds(period, day, user=user)
    for _index in range(abs(shift)):
        neighbour = start - timedelta(days=1) if shift < 0 else end + timedelta(days=1)
        start, end = formatter.period_bounds(period, neighbour, user=user)
    return start, end
