"""
Horilla generics forms package.

Re-exports form classes and widgets from submodules so callers can use:
from horilla.contrib.generics.forms import HorillaModelForm, KanbanGroupByForm
"""

from horilla.contrib.generics.forms.constants import HORILLA_FORM_EXCLUDE

from horilla.contrib.generics.forms.generics import (
    GroupByForm,
    KanbanGroupByForm,
    TimelineSpanByForm,
    ColumnSelectionForm,
    SaveFilterListForm,
    HorillaHistoryForm,
    RowField,
    HorillaAttachmentForm,
    PhoneField,
)
from horilla.contrib.generics.forms.widgets import (
    SELECT2_CLASS,
    CheckboxGridSelectMultiple,
    CustomFileInput,
    DayQuickFillWidget,
    HorillaSelect,
    PasswordInputWithEye,
    PhoneWidget,
    RowFieldWidget,
)
from horilla.contrib.generics.forms.multi_step import HorillaMultiStepForm
from horilla.contrib.generics.forms.single_step import HorillaModelForm

__all__ = [
    # Base Forms
    "GroupByForm",
    "KanbanGroupByForm",
    "TimelineSpanByForm",
    "ColumnSelectionForm",
    "SaveFilterListForm",
    "PasswordInputWithEye",
    "HorillaHistoryForm",
    "RowFieldWidget",
    "RowField",
    "CustomFileInput",
    "HorillaAttachmentForm",
    "CheckboxGridSelectMultiple",
    "DayQuickFillWidget",
    "HorillaSelect",
    "SELECT2_CLASS",
    # Phone widgets
    "PhoneWidget",
    "PhoneField",
    # Multi-step Forms
    "HorillaMultiStepForm",
    # Single-step Forms
    "HorillaModelForm",
    # Shared exclude list
    "HORILLA_FORM_EXCLUDE",
]
