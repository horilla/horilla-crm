"""
Parsing helpers for the data import.

They make an import read values the way the create form does: dates and times
in the user's own formats, date-times in the user's timezone (stored as UTC by
Django), and numbers with thousands separators.
"""

# Standard library imports
import math
import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

# Third-party imports (Django)
from django.utils import timezone

INTEGER_TYPES = {
    "IntegerField",
    "BigIntegerField",
    "SmallIntegerField",
    "PositiveIntegerField",
    "PositiveSmallIntegerField",
    "PositiveBigIntegerField",
}
CONVERTED_TYPES = INTEGER_TYPES | {
    "DecimalField",
    "FloatField",
    "BooleanField",
    "DateField",
    "DateTimeField",
    "TimeField",
}

_DATE_FALLBACK_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"]
_DATETIME_FALLBACK_FORMATS = [
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%d/%m/%Y %H:%M",
    "%Y-%m-%d %I:%M:%S %p",
    "%m/%d/%Y %I:%M:%S %p",
    "%d/%m/%Y %I:%M:%S %p",
]
_TIME_FALLBACK_FORMATS = [
    "%H:%M:%S",
    "%H:%M",
    "%I:%M:%S %p",
    "%I:%M %p",
    "%H:%M:%S.%f",
]
_TRUE_VALUES = {"true", "1", "yes", "on", "t", "y"}
_FALSE_VALUES = {"false", "0", "no", "off", "f", "n"}


# ---------------------------------------------------------------------------
# Files and cells
# ---------------------------------------------------------------------------


def is_csv_file(path):
    """True when the file name ends with .csv, whatever its letter case."""
    return str(path).lower().endswith(".csv")


def csv_encoding(full_path):
    """UTF-8 (with or without BOM) when the file decodes as that, else Windows-1252."""
    try:
        with open(full_path, "r", encoding="utf-8-sig", newline="") as handle:
            while handle.read(1 << 20):
                pass
        return "utf-8-sig"
    except UnicodeDecodeError:
        return "cp1252"


def open_csv(full_path):
    """Open a CSV file for the csv module, tolerating a BOM and Windows encodings."""
    encoding = csv_encoding(full_path)
    return open(
        full_path,
        "r",
        encoding=encoding,
        errors="replace" if encoding == "cp1252" else "strict",
        newline="",
    )


def clean_cell(value):
    """
    Normalise a cell read from a file.

    Empty cells (None/NaN/NaT) become ``""``, pandas Timestamps become
    ``datetime``, whole floats such as ``5.0`` become ``5`` and strings are
    stripped. Dates, times and booleans are kept as they are.
    """
    if value is None:
        return ""
    if type(value).__name__ == "NaTType":
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        if value.is_integer():
            return int(value)
        return value
    if hasattr(value, "to_pydatetime"):
        return value.to_pydatetime()
    if isinstance(value, str):
        return value.strip()
    return value


def cell_text(value):
    """Text form of a cell: what a user would read in the file."""
    value = clean_cell(value)
    if isinstance(value, datetime):
        if value.time() == time.min:
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value).strip()


# ---------------------------------------------------------------------------
# Dates and times
# ---------------------------------------------------------------------------


def import_timezone(user=None, company=None):
    """The timezone date-times in the file are written in: user, then company, then current."""
    for source in (user, company):
        name = getattr(source, "time_zone", None)
        if name:
            try:
                return ZoneInfo(str(name))
            except Exception:  # pylint: disable=broad-exception-caught
                continue
    return timezone.get_current_timezone()


def _formats(user, company, attribute, fallback):
    """The user's format, the company's format, then the fallback formats."""
    formats = []
    for source in (user, company):
        fmt = getattr(source, attribute, None)
        if fmt and fmt not in formats:
            formats.append(fmt)
    return formats + [f for f in fallback if f not in formats]


def _strptime(text, formats):
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _parse_datetime_text(text, user, company):
    """Parse text into a (possibly naive) datetime, or raise ValueError."""
    parsed = _strptime(
        text,
        _formats(user, company, "date_time_format", _DATETIME_FALLBACK_FORMATS),
    )
    if parsed is not None:
        return parsed
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    parsed = _strptime(
        text, _formats(user, company, "date_format", _DATE_FALLBACK_FORMATS)
    )
    if parsed is not None:
        return parsed
    raise ValueError(f"Invalid date and time '{text}'")


def parse_date(raw, user=None, company=None):
    """Parse a date cell. Returns ``None`` for an empty cell."""
    raw = clean_cell(raw)
    if raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    text = str(raw)
    parsed = _strptime(
        text, _formats(user, company, "date_format", _DATE_FALLBACK_FORMATS)
    )
    if parsed is not None:
        return parsed.date()
    try:
        # A date with a time, such as "2024-05-01 00:00:00".
        return _parse_datetime_text(text, user, company).date()
    except ValueError as exc:
        raise ValueError(
            f"Invalid date '{text}'. Use your date format or YYYY-MM-DD"
        ) from exc


def parse_datetime(raw, user=None, company=None, tz=None):
    """
    Parse a date-time cell into an aware datetime.

    A value without a timezone is read in the user's timezone, exactly like a
    value typed into the create form; Django stores it as UTC. ``tz`` is the
    timezone the file's values are written in, when the user chose one.
    """
    raw = clean_cell(raw)
    if raw == "":
        return None
    if isinstance(raw, datetime):
        parsed = raw
    elif isinstance(raw, date):
        parsed = datetime.combine(raw, time.min)
    else:
        parsed = _parse_datetime_text(str(raw), user, company)
    if timezone.is_naive(parsed):
        parsed = parsed.replace(tzinfo=tz or import_timezone(user, company))
    return parsed


def parse_time(raw, user=None, company=None):
    """Parse a time cell. Returns ``None`` for an empty cell."""
    raw = clean_cell(raw)
    if raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.time()
    if isinstance(raw, time):
        return raw
    text = str(raw)
    parsed = _strptime(
        text, _formats(user, company, "time_format", _TIME_FALLBACK_FORMATS)
    )
    if parsed is None:
        raise ValueError(f"Invalid time '{text}'. Use your time format or HH:MM")
    return parsed.time()


# ---------------------------------------------------------------------------
# Numbers and booleans
# ---------------------------------------------------------------------------


def parse_number(raw):
    """
    Parse a number written with thousands separators, in the western
    (1,234.56), european (1.234,56) or indian (12,34,567.89) style.
    """
    raw = clean_cell(raw)
    if isinstance(raw, bool):
        raise ValueError(f"Invalid number '{raw}'")
    if isinstance(raw, (int, Decimal)):
        return Decimal(raw)
    if isinstance(raw, float):
        return Decimal(str(raw))
    text = str(raw).replace(" ", "").replace(" ", "")
    text = re.sub(r"^[^\d+\-.,]+|[^\d.,]+$", "", text)
    if not text:
        raise ValueError(f"Invalid number '{raw}'")

    has_comma, has_dot = "," in text, "." in text
    if has_comma and has_dot:
        decimal_sep = "," if text.rfind(",") > text.rfind(".") else "."
        thousands_sep = "." if decimal_sep == "," else ","
        text = text.replace(thousands_sep, "").replace(decimal_sep, ".")
    elif has_comma:
        if text.count(",") > 1 or re.fullmatch(r"[+-]?\d{1,3},\d{3}", text):
            text = text.replace(",", "")
        else:
            text = text.replace(",", ".")
    elif has_dot and text.count(".") > 1:
        if not re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", text):
            raise ValueError(f"Invalid number '{raw}'")
        text = text.replace(".", "")

    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid number '{raw}'") from exc
    if not number.is_finite():
        raise ValueError(f"Invalid number '{raw}'")
    return number


def parse_boolean(raw):
    """Parse a boolean cell. Returns ``None`` for an empty cell."""
    raw = clean_cell(raw)
    if raw == "":
        return None
    if isinstance(raw, bool):
        return raw
    text = str(raw).lower().strip()
    if text in _TRUE_VALUES:
        return True
    if text in _FALSE_VALUES:
        return False
    raise ValueError(
        f"Invalid boolean value '{raw}'. Valid values are: true, false, 1, 0, yes, no, on, off"
    )


def convert_value(field_type, raw, user=None, company=None, nullable=False, tz=None):
    """
    Convert a cell to the Python value for a model field type.

    Raises ``ValueError`` with a readable message when the value cannot be read.
    Types that need no conversion come back as text.
    """
    if field_type not in CONVERTED_TYPES:
        return cell_text(raw)

    raw = clean_cell(raw)
    if field_type == "BooleanField":
        value = parse_boolean(raw)
        if value is None:
            return None if nullable else False
        return value
    if raw == "":
        return None
    if field_type in INTEGER_TYPES:
        number = parse_number(raw)
        if number != number.to_integral_value():
            raise ValueError(f"Invalid whole number '{raw}'")
        return int(number)
    if field_type == "DecimalField":
        return parse_number(raw)
    if field_type == "FloatField":
        return float(parse_number(raw))
    if field_type == "DateField":
        return parse_date(raw, user, company)
    if field_type == "DateTimeField":
        return parse_datetime(raw, user, company, tz)
    return parse_time(raw, user, company)
