"""Template filters for forecast module."""

# Standard library imports
import unicodedata
from decimal import ROUND_HALF_UP, Decimal

# Third-party imports (Django)
from django import template
from django.template.defaultfilters import floatformat
from django.utils.translation import gettext as _

register = template.Library()


@register.filter
def sum_amounts(opportunities):
    """
    Sum the amounts of all opportunities
    """
    if not opportunities:
        return 0

    total = 0
    for opp in opportunities:
        if hasattr(opp, "amount") and opp.amount:
            total += opp.amount

    return total


@register.filter
def get_attr(obj, name):
    """
    Read an attribute by name, e.g. ``row|get_attr:"closed_trend"``.
    Returns an empty string when the object has no such attribute.
    """
    return getattr(obj, name, "")


@register.filter
def measure(row, name):
    """
    Read one forecast measure of a row for the row's own forecast type.

    ``row|measure:"closed"`` gives ``closed_quantity`` for a quantity forecast and
    ``closed_amount`` otherwise. A missing or empty value counts as 0.
    """
    forecast_type = getattr(row, "forecast_type", None)
    suffix = (
        "quantity"
        if forecast_type is not None and forecast_type.is_quantity_based
        else "amount"
    )
    return getattr(row, f"{name}_{suffix}", 0) or 0


@register.simple_tag(takes_context=True)
def forecast_currency_label(context):
    """
    The unit shown in the forecast column headers.

    Forecast amounts are stored in the company's default currency, so the label comes
    from Currency Management: the currency code, or its symbol when the company chose
    symbols. Falls back to the company's currency code when no default is set.
    """
    currency = context.get("default_currency")
    if currency is not None:
        return currency.get_display_label()
    return context.get("currency_symbol") or ""


def _money_parts(context, currency):
    """
    What a currency adds to a number: its label, whether it goes after the number and
    whether a pure sign sits against it (₹100, but INR 100). Worked out once per
    currency for the whole request, not once per cell. (Kept on the request: each
    included template renders in its own isolated state, so the render context would
    forget it between cells.)
    """
    request = context.get("request")
    store = getattr(request, "_forecast_money_parts", None)
    if store is None:
        store = {}
        if request is not None:
            request._forecast_money_parts = store
    parts = store.get(currency.pk)
    if parts is None:
        label = currency.get_display_label()
        after = (
            getattr(currency.company, "currency_symbol_position", "before") == "after"
        )
        glued = not after and all(unicodedata.category(ch) == "Sc" for ch in label)
        parts = (label, after, glued, currency.decimal_places or 0)
        store[currency.pk] = parts
    return parts


@register.simple_tag(takes_context=True)
def forecast_amount(context, value, row=None, absolute=False, precise=False):
    """
    Format a forecast figure with its unit, as the table shows it.

    Amounts follow the company's Currency Management settings: currency code or
    symbol, its position, rounding, and the viewing user's number format. The table
    shows whole numbers to stay readable; ``precise`` keeps the currency's decimal
    places (used for hover text). Quantities are shown as "N deals". ``absolute``
    drops the sign, for gaps shown as "over target".
    """
    value = value or 0
    if absolute:
        value = abs(value)
    forecast_type = getattr(row, "forecast_type", None)
    if forecast_type is not None and forecast_type.is_quantity_based:
        return f"{floatformat(value, '0g')} {_('deals')}"
    currency = context.get("default_currency")
    if currency is None:
        return floatformat(value, "0g")
    request = context.get("request")
    user = getattr(request, "user", None)
    if precise:
        return currency.display_with_symbol(value, user=user)
    rounded = Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    label, after, glued, places = _money_parts(context, currency)
    text = currency.format_amount(rounded, user=user)
    # drop the ".00" part, whatever separator the number format uses
    if places > 0:
        text = text[: -(places + 1)]
    # same placement as Currency Management's own display
    if after:
        return f"{text} {label}"
    return f"{label}{text}" if glued else f"{label} {text}"
