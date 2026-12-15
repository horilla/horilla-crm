"""
Permission registry for Horilla core models.

This module provides a decorator and a set to manage models that should be
excluded from permission checks.
"""

PERMISSION_EXEMPT_MODELS = {
    "Session",
    "Migration",
    "LogEntry",
    "Group",
    "Permission",
    "ContentType",
    "Attachment",
}


# Apps whose models come from Django or a third-party package: their permission
# rows are never removed, even when a model is in PERMISSION_EXEMPT_MODELS.
PERMISSION_PROTECTED_APPS = {
    "auth",
    "contenttypes",
    "sessions",
    "admin",
    "django_summernote",
    "auditlog",
}


def permission_exempt_model(cls):
    """
    Decorator to mark a model to be excluded from permission checks.

    The model is hidden from the roles and permissions list and gets no
    permission rows at all: Django's add/change/delete/view permissions are
    switched off here (``default_permissions = ()``, which also stops Horilla's
    own/export permissions being created), and rows left from earlier
    versions are removed after migrate.

    Usage:
        @permission_exempt_model
        class HorillaModel(models.Model):
            ...
    """
    PERMISSION_EXEMPT_MODELS.add(cls.__name__)
    cls._meta.default_permissions = ()
    return cls


def supports_own_permissions(model):
    """
    Return True if the "own" permissions (view_own, change_own, add_own,
    delete_own, export_own) mean something for `model`: it names its owner
    (OWNER_FIELDS), decides ownership itself (is_owned_by), is reachable through
    another record (view_access_parent), grants per-record access
    (granted_access_filter).
    """
    if getattr(model, "OWNER_FIELDS", None):
        return True
    for hook in ("is_owned_by", "view_access_parent", "granted_access_filter"):
        if hasattr(model, hook):
            return True
    return False


def is_permission_exempt(model):
    """
    Return True if `model` must be excluded from permission listings/bulk actions.

    Covers the static exemption set as well as HorillaCoreModel extension
    classes (`_inherit`/`_inherit_model`), which exist only to inject
    fields/methods onto another model and must never be treated as
    permission-able models in their own right — even if the extension
    attribute is misused and Django ends up registering them as real models.
    """
    if model.__name__ in PERMISSION_EXEMPT_MODELS:
        return True
    if getattr(model, "_inherit_model", None):
        return True
    return False
