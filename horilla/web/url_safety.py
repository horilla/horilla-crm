"""
Safe redirect URL validation for Horilla.

Prevents open redirects (CWE-601) using Django's url_has_allowed_host_and_scheme.
"""

from urllib.parse import urlparse

from django.utils.http import url_has_allowed_host_and_scheme


def safe_url(request, next_url, fallback="/"):
    """
    Return next_url if it is safe for redirects, otherwise fallback.
    Prevents open redirects (CWE-601) using url_has_allowed_host_and_scheme.
    """
    if not next_url:
        return fallback
    # A view may pass a reverse_lazy() address, which urlparse() cannot read.
    next_url = str(next_url)
    if not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return fallback
    # A bare word such as "abc" passes the host check, but redirect() would then
    # try to reverse it as a URL name and fail; only paths and full URLs are valid.
    parsed = urlparse(next_url)
    if not parsed.netloc and not next_url.startswith("/"):
        return fallback
    return next_url
