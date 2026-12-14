"""
Give existing export schedules a mail server (step 4 of 4).

Before ``ExportSchedule.mail_server`` existed, every scheduled export went out
through one global server. For each schedule that has no server yet:

1. the company's primary outgoing server;
2. otherwise the company's oldest active outgoing server;
3. otherwise a global (company-less) outgoing server, primary first, then the
   oldest, because that is what the sender used before this field existed;
4. otherwise it stays empty: the admin picks a server on the schedule's page.

Schedules that already have a server are left alone, so running this twice
changes nothing. The choice is only a default, so reversing does nothing.

A separate migration on purpose: it writes rows, and the table was altered in
the migrations before it (PostgreSQL "pending trigger events").
"""

from django.db import migrations


def _pick(servers):
    """The primary server of ``servers`` if any, else the oldest one."""
    ordered = servers.order_by("created_at", "pk")
    return ordered.filter(is_primary=True).first() or ordered.first()


def assign_mail_servers(apps, schema_editor):
    """Fill ``mail_server`` on schedules that do not have one yet."""
    export_schedule = apps.get_model("mail", "ExportSchedule")
    mail_configuration = apps.get_model("mail", "HorillaMailConfiguration")

    # ``_base_manager`` is a plain manager: the company-scoped manager of the
    # real models does not exist for historical models.
    outgoing = mail_configuration._base_manager.filter(
        mail_channel="outgoing", is_active=True
    )
    global_server = _pick(outgoing.filter(company__isnull=True))

    server_by_company = {}
    pending = export_schedule._base_manager.filter(mail_server__isnull=True)
    for schedule_id, company_id in pending.values_list("pk", "company_id"):
        if company_id not in server_by_company:
            company_server = (
                _pick(outgoing.filter(company_id=company_id))
                if company_id is not None
                else None
            )
            server_by_company[company_id] = company_server or global_server
        server = server_by_company[company_id]
        if server is not None:
            # ``update()`` leaves ``updated_at`` alone and sends no signals.
            export_schedule._base_manager.filter(pk=schedule_id).update(
                mail_server=server
            )


class Migration(migrations.Migration):
    """Data migration: pick a default mail server for existing schedules."""

    dependencies = [
        ("mail", "0013_exportschedule_table_and_content_type"),
    ]

    # Core stops knowing the model only after mail has moved it. Declared here,
    # not as a core dependency, so core's migrations never require the mail app.
    run_before = [
        ("core", "0019_remove_exportschedule"),
    ]

    operations = [
        migrations.RunPython(assign_mail_servers, migrations.RunPython.noop),
    ]
