"""Date/time template filters using user/company format and timezone."""

# Standard library imports
from datetime import datetime

# Third-party imports (Django)
from dateutil import parser as dateutil_parser

# First party imports (Horilla)
from horilla.utils import timezone

# Local imports
from ._registry import register
from ._shared import _get_request_user_company, format_datetime_value


@register.filter
def user_datetime_format(value):
    """
    Format a date, datetime, or time using the request user's format,
    falling back to company format. Use in templates: {{ value|user_datetime_format }}

    Returns formatted string for date/datetime/time; passes through other values.
    """
    _, user, company = _get_request_user_company()
    result = format_datetime_value(
        value, user=user, company=company, convert_timezone=True
    )
    return result if result is not None else value


@register.filter
def user_datetime_format_display(value):
    """
    Same as user_datetime_format but also accepts pre-formatted date/datetime
    strings (e.g. from auditlog changes_display_dict). Parses the string and
    re-formats with the user's format. Use in history "updated" section so
    dates match the rest of the page: {{ value|user_datetime_format_display }}
    """
    _, user, company = _get_request_user_company()
    result = format_datetime_value(
        value, user=user, company=company, convert_timezone=True
    )
    if result is not None:
        return result
    # Parse pre-formatted date/datetime strings and re-format with user format
    if (
        isinstance(value, str)
        and value
        and value not in ("--", "None", "none")
        and dateutil_parser
    ):
        try:
            parsed = dateutil_parser.parse(value)
            if isinstance(parsed, datetime) and timezone.is_naive(parsed):
                parsed = timezone.make_aware(parsed, timezone.get_default_timezone())
            result = format_datetime_value(
                parsed, user=user, company=company, convert_timezone=True
            )
            if result is not None:
                return result
        except (ValueError, TypeError, OverflowError):
            pass
    return value


@register.filter
def month_year(value):
    """
    Format a date as month and year, e.g. ``Dec 2026``, in the user's calendar
    (Jalali when that extension is active). Use in templates:
    ``{{ value|month_year }}``

    Returns ``""`` for an empty value and passes other non-date values through.
    """
    if not value:
        return ""
    # Lazy import: avoid cycles with extension bootstrap / generics imports.
    from horilla.extension.formatting import get_datetime_formatter

    _, user, _ = _get_request_user_company()
    if isinstance(value, datetime):
        value = value.date()
    if not hasattr(value, "strftime"):
        return value
    return get_datetime_formatter().format_date(value, "%b %Y", user=user)


@register.filter
def short_date(value):
    """
    Format a date or datetime as day, month and year, e.g. ``18 Dec 2026``, in
    the user's calendar (Jalali when that extension is active). Use in templates:
    ``{{ value|short_date }}``

    Returns ``""`` for an empty value and passes other non-date values through.
    """
    if not value:
        return ""
    # Lazy import: avoid cycles with extension bootstrap / generics imports.
    from horilla.extension.formatting import get_datetime_formatter

    _, user, _ = _get_request_user_company()
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        value = value.date()
    if not hasattr(value, "strftime"):
        return value
    return get_datetime_formatter().format_date(value, "%d %b %Y", user=user)
