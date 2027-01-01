"""Every message shown to the user can be translated."""

# Standard library imports
import ast
from pathlib import Path

# Third-party imports (Django)
from django.conf import settings
from django.test import SimpleTestCase

LEVELS = {"debug", "info", "success", "warning", "error"}
GETTEXT = {"_", "gettext", "gettext_lazy"}


def _is_messages_call(node):
    """Whether ``node`` is ``messages.success(...)`` or another level of it."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in LEVELS
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "messages"
        and len(node.args) > 1
    )


def _is_plain_text(node):
    """Whether ``node`` is a text literal, or gettext around an f-string."""
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in GETTEXT
        and bool(node.args)
        and isinstance(node.args[0], ast.JoinedStr)
    )


class TranslatableMessagesTests(SimpleTestCase):
    """``django.contrib.messages`` calls pass a text that gettext can look up."""

    def test_no_message_is_a_plain_string(self):
        """
        A literal, or an f-string (its text differs on every call), never matches
        a catalog entry, so the toast stays in English. Use
        ``_("... %(name)s") % {"name": name}``.
        """
        root = Path(settings.BASE_DIR)
        found = []
        for package in ("horilla", "horilla_crm", "calls", "booking"):
            for path in sorted((root / package).rglob("*.py")):
                if "tests" in path.parts or path.name == "tests.py":
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8-sig"))
                found += [
                    f"{path.relative_to(root)}:{node.lineno}"
                    for node in ast.walk(tree)
                    if _is_messages_call(node) and _is_plain_text(node.args[1])
                ]
        self.assertEqual(found, [])
