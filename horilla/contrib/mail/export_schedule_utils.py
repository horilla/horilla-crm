"""
Helpers for scheduled exports: choosing the outgoing mail server a schedule is
sent through, and the error raised when no server can send it.
"""

# First party imports (Horilla)
from horilla.db.models import Q

# Local imports
from .models import ExportSchedule, HorillaMailConfiguration


class ExportMailError(Exception):
    """A scheduled export could not be emailed (no mail server, or the send failed)."""


def get_outgoing_mail_servers(company):
    """
    Active outgoing mail servers a company's scheduled exports can use: its
    own servers plus the global (company-less) ones, primary first, then the
    oldest created.

    ``all_objects`` on purpose: the default manager hides global servers from a
    request that has a company, and the scheduled task has no request at all.
    """
    return (
        HorillaMailConfiguration.all_objects.filter(
            mail_channel="outgoing", is_active=True
        )
        .filter(Q(company=company) | Q(company__isnull=True))
        .order_by("-is_primary", "created_at", "pk")
    )


def get_default_export_mail_server(company):
    """
    The mail server a schedule starts with when none was saved on it:

    1. the company's primary outgoing server;
    2. otherwise the company's oldest outgoing server;
    3. otherwise the global primary, then the oldest global server.

    Returns ``None`` when no outgoing server is available.
    """
    servers = list(get_outgoing_mail_servers(company))
    company_id = getattr(company, "pk", None)
    for group in (
        [s for s in servers if company_id and s.company_id == company_id],
        [s for s in servers if s.company_id is None],
    ):
        # ``servers`` is ordered primary first, then oldest, so the first
        # entry of each group is the one to use.
        if group:
            return group[0]
    return None


def resolve_export_mail_server(company, preferred=None):
    """
    The server a scheduled export is sent through: the one saved on the
    schedule when it is still usable, otherwise the default for the company.
    """
    if ExportSchedule.is_usable_mail_server(preferred, company):
        return preferred
    return get_default_export_mail_server(company)


def build_mail_server_context(company, saved_server=None, posted_id=None):
    """
    Context for the "Send via mail server" select: the servers to list and the
    one to preselect (the posted one, else the saved one, else the default).
    """
    servers = list(get_outgoing_mail_servers(company))
    selected = next((s for s in servers if str(s.pk) == str(posted_id or "")), None)
    if selected is None and ExportSchedule.is_usable_mail_server(saved_server, company):
        selected = saved_server
    if selected is None:
        selected = get_default_export_mail_server(company)
    return {
        "mail_servers": servers,
        "selected_mail_server_id": selected.pk if selected else None,
    }
