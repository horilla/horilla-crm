# DateTimeFormatter (`horilla.contrib.generics.formatting`)

Gregorian date/time **formatting and parsing** used by template tags and views. Calendar extension apps override methods via [`_inherit_formatter`](../../extension/formatting/inherit.md).

---

## Package

```text
horilla/contrib/generics/formatting/
├── __init__.py       # re-exports DateTimeFormatter
└── datetime.py       # DateTimeFormatter
```

```python
from horilla.contrib.generics.formatting import DateTimeFormatter
```

Do not instantiate this class in app code for display/parse. Use the composed instance:

```python
from horilla.extension.formatting import get_datetime_formatter

formatter = get_datetime_formatter()
formatter.format(value, user=user, company=company)
formatter.parse_date(raw, user=user)
formatter.parse_datetime(raw, user=user)
```

---

## `DateTimeFormatter.format(value, user=None, company=None, convert_timezone=True)`

| Input | Result |
|-------|--------|
| `None` | `""` |
| `datetime` | timezone convert (optional), then `format_datetime` |
| `date` | `format_date` |
| `time` | `format_time` |
| other | `None` |

Format string priority (datetime / date / time):

1. matching field on `user`
2. matching field on `company`
3. `"%Y-%m-%d %H:%M:%S"` / `"%Y-%m-%d"` / `"%I:%M:%S %p"`

Timezone for datetimes: `user.time_zone`, else `company.time_zone`. Naive values are made aware with Django’s default timezone before conversion. If neither has a usable timezone, aware values fall back to `timezone.localtime` (server timezone) instead of staying in raw UTC. If `convert_timezone=False` and the value is aware, it is normalized with `timezone.localtime`.

---

## Override hooks — format

| Method | Default |
|--------|---------|
| `format_datetime(value, fmt, *, user=None)` | `value.strftime(fmt)` |
| `format_date(value, fmt, *, user=None)` | `value.strftime(fmt)` |
| `format_time(value, fmt, *, user=None)` | `value.strftime(fmt)` |

On `strftime` errors, each method falls back to the default format for that type.

---

## Override hooks — parse

| Method | Default |
|--------|---------|
| `parse_date(value, *, user=None)` | Django `parse_date` |
| `parse_datetime(value, *, user=None)` | Django `parse_datetime`, then `%Y-%m-%dT%H:%M` |

Returns `None` when the string cannot be parsed. Calendar extensions (e.g. Jalali) override these so Shamsi input works when the user calendar is active.

`user` is passed through so extensions can read a per-user date system without changing call-site signatures.

---

## Override hooks — periods

| Method | Default |
|--------|---------|
| `period_bounds(period, day, *, user=None)` | Inclusive `(start, end)` dates of the `"week"`, `"month"`, `"quarter"` or `"year"` that contains `day`; `(None, None)` for any other `period` |

The default is Gregorian, with weeks starting on Monday (`"week"`: Monday to Sunday; `"month"`: first to last day of the month; `"quarter"`: three months from January, April, July or October; `"year"`: 1 January to 31 December). A calendar extension overrides it so "This Week" and "This Month", and the weeks, months, quarters and years a chart groups by, follow the calendar the user reads dates in; `user` is passed so the extension can read a per-user date system.

The Jalali extension (`horilla_jalali/calendar.py`, `shamsi_period_bounds(period, day)`) returns the Gregorian dates of the Shamsi period: the week runs Saturday to Friday, a quarter is three Shamsi months starting at Farvardin, Tir, Mehr or Dey, and a year runs from 1 Farvardin to the last day of Esfand. It returns `None` for any other `period`, so the Gregorian default applies.

Dashboard charts use this through `bucket_bounds(day, period)` in `horilla/contrib/dashboard/utils.py` (see [conditions_and_groupings.md](../../dashboard/conditions_and_groupings.md#date-buckets-date_bucket_series-date_bucket_chart_data)).

`horilla.utils.date_ranges.get_preset_date_bounds(date_range, today, user=None)` (used by the history and dashboard date-range presets) asks `get_datetime_formatter().period_bounds(...)` for `this_week` and `this_month`. `today` and `yesterday` are computed directly, and an unknown key returns `(None, None)`. The formatter is imported inside the function because the formatter's app may import `date_ranges`.

---

## Consumers

| Consumer | Usage |
|----------|--------|
| `format_datetime_value()` in [`_shared.py`](../templatetags/horilla_tags/_shared.md) | `get_datetime_formatter().format(...)` |
| Inline edit display | `format_datetime_value(...)` after timezone conversion |
| List filter row rebuild | `HorillaListView.parse_filter_date_value` / `parse_filter_datetime_value` → formatter `parse_*` |
| Bulk update coercion | `HorillaBulkUpdateMixin.parse_bulk_date_value` / `parse_bulk_datetime_value` → formatter `parse_*` |
| Date-range presets | `get_preset_date_bounds()` → formatter `period_bounds` for `this_week` / `this_month` |
| Relative-date filters | `get_relative_date_bounds()` and `get_report_date_bounds()` → `horilla.utils.date_ranges.get_calendar_period(period, day, shift=0, user=None)` → formatter `period_bounds` |
| Chart and report labels | `format_date_pattern(value, fmt)` (`horilla/contrib/utils/methods.py`) → formatter `format_date`, with a `strftime` pattern chosen by the caller (see [utils.md](../../utils/utils.md)) |

Filters `user_datetime_format` and `user_datetime_format_display` pick up composed formatters automatically. List and bulk-update do **not** import Jalali helpers or couple to each other for calendar logic.
