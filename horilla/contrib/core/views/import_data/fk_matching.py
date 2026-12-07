"""
"Match by" for foreign-key columns of the data import.

A file can refer to a related record by its name, by its ID, or by another
unique value such as an email. The user picks which one a column holds; the
import then finds the record the same way for every row.
"""

# Standard library imports
import re

# Third-party imports (Django)
from django.core.exceptions import FieldDoesNotExist

# First party imports (Horilla)
from horilla.utils.text import value_key  # noqa: F401  (re-exported for callers)
from horilla.utils.translation import gettext_lazy as _

DISPLAY = "__str__"
ID = "pk"
DEFAULT = DISPLAY

# A model lists the fields its records can be matched by (besides the shown name
# and the ID) in IMPORT_MATCH_FIELDS, for example ("email",).
MATCH_FIELDS_ATTRIBUTE = "IMPORT_MATCH_FIELDS"

OK = "ok"
MISSING = "missing"
AMBIGUOUS = "ambiguous"


def match_by_options(related_model):
    """Choices for "match by": name, ID, then the fields the model lists in IMPORT_MATCH_FIELDS."""
    options = [
        {"value": DISPLAY, "label": str(_("Name"))},
        {"value": ID, "label": str(_("ID"))},
    ]
    if related_model is None:
        return options
    # A few records show whether a field only repeats the name shown for the record
    sample = list(related_model.objects.all()[:20])
    for name in getattr(related_model, MATCH_FIELDS_ATTRIBUTE, ()):
        try:
            field = related_model._meta.get_field(name)
        except FieldDoesNotExist:
            continue
        if field.primary_key or field.is_relation or not field.concrete:
            continue
        if sample and all(str(getattr(o, name)) == str(o) for o in sample):
            continue
        label = str(field.verbose_name)
        options.append({"value": name, "label": label[:1].upper() + label[1:]})
    return options


def valid_match_by(related_model, match_by):
    """``match_by`` when it is one of the offered options, else the name."""
    allowed = {option["value"] for option in match_by_options(related_model)}
    return match_by if match_by in allowed else DEFAULT


def _id_key(value):
    """Normalise an ID written as 5, "5" or "5.0" (Excel) to "5"."""
    text = str(value).strip()
    if re.fullmatch(r"\d+(\.0+)?", text):
        return str(int(text.split(".")[0]))
    return text


def _name_key(value):
    """Name comparison key: case, spacing, "_" and "-" do not matter."""
    text = str(value).replace("_", " ").replace("-", " ")
    return " ".join(text.split()).casefold()


def _plain_key(value):
    return " ".join(str(value).split()).casefold()


class FkMatcher:
    """Find the related record a file value refers to, for one match-by choice."""

    def __init__(self, related_model, match_by=DEFAULT, choices=None):
        self.related_model = related_model
        self.match_by = valid_match_by(related_model, match_by)
        self._choices = choices
        self._by_name = None
        self._by_id = None
        self._by_field = None

    # -- indexes (built on first use) ------------------------------------
    def _records(self):
        """``(pk, display)`` pairs, from the given choices or the database."""
        if self._choices is not None:
            return [(c["id"], c["display"]) for c in self._choices]
        return [(obj.pk, str(obj)) for obj in self.related_model.objects.all()]

    @staticmethod
    def _index(pairs, key_func):
        index, ambiguous = {}, set()
        for pk, raw in pairs:
            key = key_func(raw)
            if not key:
                continue
            if key in index and index[key] != pk:
                ambiguous.add(key)
            else:
                index[key] = pk
        return index, ambiguous

    def _name_index(self):
        if self._by_name is None:
            self._by_name = self._index(self._records(), _name_key)
        return self._by_name

    def _id_index(self):
        if self._by_id is None:
            if self._choices is not None:
                pks = [c["id"] for c in self._choices]
            else:
                pks = list(self.related_model.objects.values_list("pk", flat=True))
            self._by_id = self._index([(pk, pk) for pk in pks], _id_key)
        return self._by_id

    def _field_index(self):
        if self._by_field is None:
            pairs = self.related_model.objects.values_list("pk", self.match_by)
            self._by_field = self._index(pairs, _plain_key)
        return self._by_field

    # -- lookup -----------------------------------------------------------
    @staticmethod
    def _hit(index, key):
        mapping, ambiguous = index
        if key in ambiguous:
            return None, AMBIGUOUS
        if key in mapping:
            return mapping[key], OK
        return None, MISSING

    def resolve(self, file_value):
        """Return ``(pk, status)``; status is "ok", "missing" or "ambiguous"."""
        text = str(file_value).strip()
        if not text:
            return None, MISSING
        if self.match_by == ID:
            return self._hit(self._id_index(), _id_key(text))
        if self.match_by == DISPLAY:
            return self._hit(self._name_index(), _name_key(text))
        return self._hit(self._field_index(), _plain_key(text))
