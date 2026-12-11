"""
What a model adds to the components of the Add Component form beyond its own fields.

A table component lists model fields. Some models have more worth showing or doing
in a table: a review job's ``record`` is a method (the record under review, not a
column), and a pending review has a Review button. A module registers those here, and
every table component of that model offers the extra columns and shows the row actions.

A model can also decide whose records a component reads (``own_records``), for records
that belong to a user through more than a field, like an approval that waits for them.
"""

# First party imports (Horilla)
from horilla.contrib.generics.views.helpers.queryset_utils import (
    get_queryset_for_module,
    get_viewable_queryset,
)

_EXTRAS = {}


def register_table_extras(model, columns=None, actions=None, own_records=None):
    """
    Let table components of ``model`` offer and show more than its fields.

    ``columns`` is a list of ``(name, label)``: attributes or methods of the model that
    can be picked as a table column. ``actions`` is a list of row actions as a list view
    declares them (``action``, ``src``, ``attrs`` ...), or a function that returns it,
    for actions that can only be imported once the apps are loaded.

    ``own_records`` is ``function(user, queryset)`` returning the records of ``queryset``
    that belong to ``user``. A model with it is offered to every user, and its
    components read only those records, whatever the user's view permission.
    """
    _EXTRAS[model] = {
        "columns": list(columns or []),
        "actions": actions or [],
        "own_records": own_records,
    }


def get_extra_columns(model):
    """``(name, label)`` of the extra columns registered for ``model``."""
    return list(_EXTRAS.get(model, {}).get("columns", []))


def get_row_actions(model):
    """The row actions registered for ``model``'s tables (none by default)."""
    actions = _EXTRAS.get(model, {}).get("actions", [])
    return list(actions() if callable(actions) else actions)


def has_own_records(model):
    """Whether components of ``model`` read only the records that belong to the user."""
    return bool(_EXTRAS.get(model, {}).get("own_records"))


def get_component_queryset(user, model, viewable=False):
    """
    The records of ``model`` a component may read for ``user``: those the model says
    belong to them (see ``register_table_extras``), else what the user's permissions
    allow (``viewable``: the list view's rule, with subordinates and shared records).
    """
    own_records = _EXTRAS.get(model, {}).get("own_records")
    if own_records:
        return own_records(user, model.objects.all())
    return (get_viewable_queryset if viewable else get_queryset_for_module)(user, model)
