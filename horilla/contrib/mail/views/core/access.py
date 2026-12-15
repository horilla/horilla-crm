"""
Access rule for the mail views used from a record's Email tab.

Mail linked to a record (a lead, contact, opportunity, ...) is sent, scheduled
and edited under the permissions of that record: anyone who may change the
record may send mail from it, with no mail-model permission needed, just as
the WhatsApp tab works. A mail-model permission does not open a record the
user may not change. Mail that is not linked to a record still needs the mail
model's own permissions.
"""

from functools import wraps

from horilla.apps import apps
from horilla.contrib.core.models import HorillaContentType
from horilla.contrib.generics.views.details import check_record_change_access
from horilla.shortcuts import render

from ...models import HorillaMail


def _linked_record(request, kwargs):
    """Return the record the request's mail belongs to, or None."""
    data = request.POST if request.method == "POST" else request.GET
    model_name = request.GET.get("model_name") or data.get("model_name")
    object_id = request.GET.get("object_id") or data.get("object_id")
    try:
        if model_name and object_id:
            ct = HorillaContentType.objects.get(model=model_name.lower())
            return apps.get_model(ct.app_label, ct.model).objects.get(pk=object_id)
        pk = kwargs.get("pk") or request.GET.get("pk") or data.get("pk")
        if pk:
            draft = HorillaMail.objects.filter(pk=pk).first()
            if draft and draft.content_type and draft.object_id:
                model_class = apps.get_model(
                    draft.content_type.app_label, draft.content_type.model
                )
                return model_class.objects.get(pk=draft.object_id)
    except Exception:
        return None
    return None


def record_or_mail_permission_required(perms):
    """
    ``dispatch`` decorator: allow superusers. For mail linked to a record, only
    anyone who may change that record; for mail not linked to a record, anyone
    holding one of the mail model ``perms``.
    """

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            user = request.user
            # Anonymous users are sent to login by LoginRequiredMixin.
            if not user.is_authenticated or user.is_superuser:
                return view_func(request, *args, **kwargs)
            record = _linked_record(request, kwargs)
            if record is not None:
                if check_record_change_access(user, record):
                    return view_func(request, *args, **kwargs)
                return render(request, "403.html", status=403)
            if any(user.has_perm(perm) for perm in perms):
                return view_func(request, *args, **kwargs)
            return render(request, "403.html", status=403)

        return wrapper

    return decorator
