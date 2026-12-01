"""Template tags for context unpacking and URL-based active/open state."""

# Standard library imports
from urllib.parse import urlparse

# Third-party imports (Django)
from django.urls import Resolver404, resolve

# Local imports
from ._registry import register

#: Session key: settings page view name -> URL path of the menu item it was opened from.
SETTINGS_PARENTS_SESSION_KEY = "settings_menu_parents"


def _path(url):
    """A URL as a comparable path: no query string, no trailing slash."""
    return str(url).split("?")[0].rstrip("/")


def _parent_of_path(path, parents, item_paths):
    """Menu item path a (non-menu) page at ``path`` was opened from, or None."""
    try:
        view_name = resolve(path + "/").view_name
    except Resolver404:
        try:
            view_name = resolve(path).view_name
        except Resolver404:
            return None
    parent = parents.get(view_name)
    return parent if parent in item_paths else None


def get_active_settings_item(context):
    """
    URL path of the settings menu item the current page belongs to, or None.

    A page that is not a menu item itself (a record's detail page) belongs to
    the item it was opened from: HTMX sends that list as ``HX-Current-URL``,
    and it is kept in the session per view so a reload keeps the group open.
    """
    request = context.get("request")
    if not request or not request.resolver_match:
        return None
    if hasattr(request, "_active_settings_item"):
        return request._active_settings_item

    item_paths = {
        _path(item["url"])
        for group in context.get("settings_menu") or []
        for item in group.get("items", [])
        if item.get("url")
    }
    path = _path(request.path)
    view_name = request.resolver_match.view_name
    session = getattr(request, "session", {})
    parents = session.get(SETTINGS_PARENTS_SESSION_KEY, {})

    active = path if path in item_paths else None
    if not active and request.headers.get("HX-Request"):
        origin = _path(urlparse(request.headers.get("HX-Current-URL", "")).path)
        # The origin is a menu item, or a page that itself belongs to one
        # (a report opened from a record's detail page).
        if origin in item_paths:
            active = origin
        elif origin:
            active = _parent_of_path(origin, parents, item_paths)
        if active and parents.get(view_name) != active:
            session[SETTINGS_PARENTS_SESSION_KEY] = {**parents, view_name: active}
    if not active and parents.get(view_name) in item_paths:
        active = parents[view_name]

    request._active_settings_item = active
    return active


@register.simple_tag(takes_context=True)
def unpack_context(context, data_dict):
    """
    Add each key/value from data_dict to the current template context.
    """
    if isinstance(data_dict, dict):
        for key, value in data_dict.items():
            context[key] = value
    return ""


@register.simple_tag(takes_context=True)
def is_active(context, *url_names):
    """
    Works with either:
    - A list of URLs: {% is_active item.active_urls %}
    - One or more URL strings: {% is_active "url_name1" "url_name2" %}
    """
    request = context.get("request")
    if not request or not request.resolver_match:
        return ""

    current_view = request.resolver_match.view_name
    current_path = request.path

    urls = []
    for arg in url_names:
        if isinstance(arg, (list, tuple)):
            urls.extend(arg)
        else:
            urls.append(arg)

    active_item = get_active_settings_item(context)
    for url in urls:
        if url in (current_view, current_path) or (
            active_item and _path(url) == active_item
        ):
            return "text-primary-600"

    return ""


@register.simple_tag(takes_context=True)
def is_open(context, *url_names):
    """Return 'open' when the current request matches any of the provided URLs.

    The function accepts a mix of argument types:
    - Strings representing view names or path strings
    - Dicts with a 'url' key
    - Lists/tuples containing any of the above

    It normalizes inputs into a set and checks against the current view name
    and the current path (without trailing slash).
    """
    request = context.get("request")
    if not request or not request.resolver_match:
        return ""

    current_path = request.path
    current_view_name = request.resolver_match.view_name

    all_urls = set()

    for item in url_names:
        if isinstance(item, dict) and "url" in item:
            all_urls.add(item["url"].rstrip("/"))
        elif isinstance(item, (list, tuple)):
            for sub_item in item:
                if isinstance(sub_item, dict) and "url" in sub_item:
                    all_urls.add(sub_item["url"].rstrip("/"))
                elif isinstance(sub_item, str):
                    all_urls.add(sub_item)
        elif isinstance(item, str):
            all_urls.add(item)

    active_item = get_active_settings_item(context)
    if (
        current_view_name in all_urls
        or current_path.rstrip("/") in all_urls
        or (active_item and active_item in {_path(u) for u in all_urls})
    ):
        return "open"
    return ""


@register.simple_tag(takes_context=True)
def is_open_collapse(context, *url_names):
    """
    Returns 'rotate-90' if the current view matches any given URL or view name.
    Handles both cases:
      1. A tuple of dictionaries containing 'url' keys
      2. A tuple of view name strings
    """
    request = context.get("request")
    if not request or not request.resolver_match:
        return ""

    current_view = request.resolver_match.view_name
    current_path = request.path

    urls_to_check = set()

    for item in url_names:
        if isinstance(item, (list, tuple)):
            for entry in item:
                if isinstance(entry, dict) and "url" in entry:
                    urls_to_check.add(entry["url"])
        elif isinstance(item, str):
            urls_to_check.add(item)

    active_item = get_active_settings_item(context)
    return (
        "rotate-90"
        if current_view in urls_to_check
        or current_path in urls_to_check
        or (active_item and active_item in {_path(u) for u in urls_to_check})
        else ""
    )
