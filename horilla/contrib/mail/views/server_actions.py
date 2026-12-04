"""
Row actions shared by the incoming and outgoing mail server lists.

Declared as ``actions`` (not a rendered ``action_method``) so the list hides the
Actions column when no row has a button the user may use.
"""

# First party imports (Horilla)
from horilla.contrib.utils.middlewares import _thread_local
from horilla.utils.translation import gettext_lazy as _


def _not_outlook(config):
    """Hide Outlook-only buttons (token refresh, login) on other servers."""
    return config.type != "outlook"


def _not_outgoing(config):
    """Hide the test mail button on servers that do not send mail."""
    return config.mail_channel != "outgoing"


def _lacks_perm(perm):
    """``disabled_if`` for a row action: disabled when the user lacks ``perm``."""

    def check(_config):
        user = getattr(getattr(_thread_local, "request", None), "user", None)
        return not (user is not None and user.has_perm(perm))

    return check


MAIL_SERVER_ACTIONS = [
    {
        "action": _("Refresh Token"),
        "src": "assets/icons/refresh_black.svg",
        "img_class": "w-4 h-4",
        "permission": "mail.view_horillamailconfiguration",
        "hidden_if": _not_outlook,
        "attrs": """
            hx-get="{get_outlook_refresh_url}"
            hx-trigger="click"
            hx-swap="none"
        """,
    },
    {
        "action": _("Login"),
        "src": "assets/icons/login.svg",
        "img_class": "w-4 h-4",
        "permission": "mail.view_horillamailconfiguration",
        "hidden_if": _not_outlook,
        "attrs": """
            onclick="window.location.href='{get_outlook_login_url}'"
        """,
    },
    {
        "action": _("Send Test Mail"),
        "src": "assets/icons/outgoing.svg",
        "img_class": "w-4 h-4",
        "permission": "mail.view_horillamailconfiguration",
        "hidden_if": _not_outgoing,
        "attrs": """
            hx-get="{get_test_email_url}"
            hx-target="#modalBox"
            hx-swap="innerHTML"
            hx-on:click="openModal()"
        """,
    },
    {
        "action": _("Edit"),
        "src": "assets/icons/edit.svg",
        "img_class": "w-4 h-4",
        # Shown disabled (not dropped) when the user lacks the permission, so a
        # row with no other button is not left blank; it does not by itself make
        # the Actions column appear.
        "disabled_if": _lacks_perm("mail.change_horillamailconfiguration"),
        "keep_disabled": True,
        "attrs": """
            hx-get="{get_edit_url}"
            hx-target="#modalBox"
            hx-swap="innerHTML"
            hx-on:click="openModal()"
        """,
    },
    {
        "action": _("Delete"),
        "src": "assets/icons/a4.svg",
        "img_class": "w-4 h-4",
        # Shown disabled (not dropped) when the user lacks the permission, so a
        # row with no other button is not left blank; it does not by itself make
        # the Actions column appear.
        "disabled_if": _lacks_perm("mail.delete_horillamailconfiguration"),
        "keep_disabled": True,
        "attrs": """
            hx-get="{get_delete_url}"
            hx-target="#deleteModeBox"
            hx-swap="innerHTML"
            hx-vals='{{"check_dependencies": "true"}}'
            hx-on:click="openDeleteModeModal()"
        """,
    },
]
