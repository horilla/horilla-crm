# Horilla Mail app — deep dive (`horilla.contrib.mail`)

## What this app does

- **Outgoing mail configuration** per channel (SMTP, etc.) via **`HorillaMailConfiguration`**.
- **Message queue / history** via **`HorillaMail`** and **`HorillaMailAttachment`** (settings label: **Outbox**).
- **Incoming mail**: messages fetched from IMAP/Outlook mailboxes are persisted as **`IncomingMail`** rows and browsable in the **Inbox** screen, with pluggable "convert this email into a record" actions contributed by other apps (e.g. CRM's `leads`/`contacts`) — see [Incoming mail / Inbox](#incoming-mail--inbox-incomingmail-actionspy-fetch_hookspy) below.
- **Reusable HTML templates** via **`HorillaMailTemplate`** (seeded from `load_template/template.json` on install).
- **Celery** tasks in `tasks.py` for async send and for the incoming-mail fetch/prune jobs; **`scheduler`** module for periodic mail jobs.
- **Scheduled exports** (`ExportSchedule`): recurring exports of the Export page, emailed to the owner through a chosen outgoing mail server. Moved here from the core app in v1.20.0 — see [Scheduled exports](#scheduled-exports-exportschedule).
- **REST API** at `mail/` for mobile/integrations.

**Architectural constraint**: this app never imports `horilla_crm` (or any other app that wants to act on incoming mail). Cross-app behavior is contributed *into* `mail` via two plain-list callback registries (`actions.py`, `fetch_hooks.py`), the same pattern `horilla/contrib/process/integration.py` uses elsewhere — `mail` only ever calls through the registered callables, it never imports the apps that register them.

---

## App startup (`apps.py`)

`MailConfig`:

| Setting | Value |
|---------|--------|
| `url_prefix` | `mail/` |
| `url_namespace` | `mail` |
| `auto_import_modules` | `registration`, `signals`, **`scheduler`**, `menu`, **`view_extensions`** |
| `celery_schedule_module` | `celery_schedules` |
| `template_files` | `["load_template/template.json"]` |
| API | `mail/` include → `horilla.contrib.mail.api.urls` |

---

## Feature registration (`registration.py`)

```text
register_feature("mail_template", "mail_template_models")
```

Models that expose themselves under **`mail_template_models`** can be selected when building mail templates with merge fields / loops (see mail template editor views).

It also registers two HTML fragments on the core Export page through `register_html` (`horilla/registry/asset_registry.py`), so core does not depend on mail for scheduling:

```text
register_html("inject_html/schedule_button.html",  slot="export_actions", page="export")
register_html("inject_html/schedule_section.html", slot="export_footer",  page="export")
```

---

## Models (`models.py`) — concepts

### `HorillaMailConfiguration`

- Stores host, port, username, **`EncryptedCharField`** for **password** and **Outlook client secret**, TLS, default from-address, **`mail_channel`** (`incoming` / `outgoing`) for limit choices on automations.
- Help text on host, port, from email, username, display name, TLS/SSL, fail silently, primary server, timeout, and the Outlook OAuth fields.

### `HorillaMail`

- One row per send attempt: headers, body snapshot, status, FK to template used, link to triggering user/company.
- `mail_status` includes `bounced`. **Sent By** (`send_by`) is recorded when sending starts (the logged-in user, or `created_by` when there is no request), so bounced and failed mails show it too. **Sent At** (`sent_at`) is set on delivered, bounced and failed mails (for failed ones it is the time of the attempt). `subject` is filled from the rendered subject when the mail came from a template.
- See [Bounce handling](#bounce-handling) below.
- **`rendered_subject`** / **`rendered_body`** — HTML/text snapshot of the template (or compose body) **persisted at send time**, so later preview of a sent message does not re-render against live template context (avoids stale or privileged context leaks).

### `HorillaMailAttachment`

- File rows bound to a parent mail message (`upload_path` pattern from `horilla.utils.upload`).
- Belongs to **exactly one** of an outgoing **`mail`** (FK → `HorillaMail`) or an incoming **`incoming_mail`** (FK → `IncomingMail`) — never both, never neither. Enforced twice: `clean()` raises a `ValidationError` (so forms/admin get a clear message), and a DB-level `CheckConstraint` (`mail_attachment_exactly_one_parent`, migration `0006`) rejects any row from a path that bypasses `save()`/`clean()` (raw SQL, `bulk_create()`).
- `is_inline` / `content_id`: derived at fetch time from the real `Content-Disposition` (IMAP) / `isInline` (Outlook Graph) flag — **not** from mere presence of a `Content-ID` header, since some senders stamp a `Content-ID` on ordinary (non-inline) file attachments too.

### `HorillaMailTemplate`

- Named template with HTML body; referenced by **Automations**, **Cadences**, and manual compose UIs.
- `title` is unique per company. `unique_error_message()` returns "A mail template with this title already exists in this company." for the `title` + `company` check, and `MailTemplateCreateUpdateView` adds save-time `ValidationError`s to the form (field errors by field, others as non-field errors) so the shared error box shows them.
- Supports the generic **"+ Add" dynamic create** popup (e.g. from the automation form). `dynamic_create_field_tools` adds **Insert Fields** (driven by `#id_content_type`) and a **Preview** button (`mail:mail_template_preview_view`, posting `#id_body, #id_subject`) beside `body`.

### `IncomingMail` and `DeletedIncomingMessageId`

See [Incoming mail / Inbox](#incoming-mail--inbox-incomingmail-actionspy-fetch_hookspy) below — kept separate since this pair of models carries its own non-obvious delete/dedup design.

---

## Forms (`forms.py`)

### `HorillaMailTemplateForm` (`forms.ModelForm`, not `HorillaModelForm`)

- **`field_order`**: `title`, `subject`, `content_type`, `body`, `company`
- **`Meta.fields = "__all__"`**
- **`Meta.exclude`**: `is_active`, `created_at`, `updated_at`, `created_by`, `updated_by`, `additional_info` — **`company` stays on the form** (manual exclude list, same effect as `keep_on_form` on `HorillaModelForm`)
- Used by **`MailTemplateCreateUpdateView`** (`FormView`, not `HorillaSingleFormView`)

### `SaveAsMailTemplateForm`

- Still uses explicit **`fields = ["title", "body", "company", "content_type"]`** (unchanged)

### Mail configuration (`HorillaModelForm`)

| Form | `keep_on_form` | `Meta.exclude` (high level) |
|------|----------------|----------------------------|
| **`HorillaMailConfigurationForm`** (outgoing SMTP) | `company` | Outlook/OAuth fields (`outlook_*`, `token`, `oauth_state`, `last_refreshed`) |
| **`IncomingHorillaMailConfigurationForm`** | `company` | Outgoing-only SMTP + Outlook/OAuth fields |
| **`OutlookMailConfigurationForm`** | `company` | SMTP fields (`host`, `port`, `from_email`, model `password`, TLS/SSL, …) + token/oauth |

Each configuration form declares a class-level **`password`** or **`outlook_client_secret`** `CharField` override. **`__init__`** required-field logic is unchanged.

**`HorillaMailConfigurationForm.clean`** rejects Use TLS and Use SSL both set to Yes. Display Name stays hidden while Dynamic Display Name is off. The outgoing backend (`HorillaDefaultMailBackend`) uses the triggering user's name as the sender only when Dynamic Display Name is off.

The compose, schedule, test mail and inbox action confirm templates, and the mail preview error, show their field and form errors with the shared `{% error_box %}` tag. The mail template form (`mail_template_form.html`) marks Title and Template Body as required (`*`) and shows field and form errors with the shared `{% error_box %}`.

### Other

- **`DynamicMailTestForm`**, **`MailTemplateSelectForm`** — plain `forms.Form`; unchanged

---

## Signals (`signals.py`)

- `auto_delete_file_on_delete` (`post_delete`, `HorillaMailAttachment`) — removes the file from storage when an attachment row is deleted.
- `remember_deleted_message_id` (`pre_delete`, `IncomingMail`) — see [Deleting incoming mail](#deleting-incoming-mail-never-refetch-without-piling-up-rows) below.

---

## Incoming mail / Inbox (`IncomingMail`, `actions.py`, `fetch_hooks.py`)

### `IncomingMail` model

One row per message fetched from any `incoming`-channel `HorillaMailConfiguration` (IMAP or Outlook). Every message is persisted here regardless of whether any CRM auto-create pipeline is configured, so the Inbox screen always has something to list.

Key fields: `mail` (FK → `HorillaMailConfiguration`, `SET_NULL`), `sender_email`, `sender_name`, `subject`, `body`, `is_html_body` (drives preview rendering — HTML bodies render with `|safe` since they're sanitized; plain-text bodies render **without** `|safe`, relying on Django's default autoescaping — never mark a plain-text body safe), `cc`, `message_id` (unique, mirrors `Lead.message_id`'s role), `in_reply_to`, `references`, `received_at`.

- `clean()` / `save()`: sanitizes `subject` (`sanitize_plain_text`) always, and `body` (`sanitize_html`) only when `is_html_body` — a model-level backstop so any future write path (admin, shell, migration) gets the same protection even if it forgets to sanitize explicitly.
- `get_converted_actions()` / `mark_action_converted(key)`: read/write the inherited `additional_info["converted_actions"]` list — **no dedicated column** was added for this; it reuses `HorillaCoreModel`'s existing JSONField under a documented key.
- No FK from `Contact`/`Lead` back to `IncomingMail` (no `source_mail` field) — linking a converted record back to its source email is done the same way `Lead.message_id` already worked: `Contact`/`Lead` carry their own `message_id` field that matches the originating `IncomingMail.message_id`, looked up on demand.

### Action registry (`actions.py`) — "what can be done with this email"

`register_incoming_mail_action(key, label, handler, icon=None, permission=None, already_exists_check=None, warning_check=None)` lets another app (e.g. `leads`, `contacts`) contribute a row-action button to the Inbox list without `mail` importing it:

- `handler(incoming_mail, request)` — performs the create/dedup work; its return value is only used by the view to render a result, `mail` never inspects it.
- `already_exists_check(incoming_mail, request) -> bool` — lets the registering app report "this sender already has a record" even for a message that was itself never converted (e.g. a second email from an already-added Contact) — used to drive hide/disable logic on the Inbox action buttons.
- `warning_check(incoming_mail, request) -> str | None` — a non-blocking warning shown in the confirm step (e.g. "this sender already has a Contact, create a Lead anyway?"), mirroring how Salesforce/HubSpot/Zoho warn rather than block when creating a Lead for someone already a Contact.
- On success, the view stores `key` into `IncomingMail.additional_info["converted_actions"]` via `mark_action_converted`.

`get_incoming_mail_actions()` / `get_incoming_mail_action(key)` read the registry back. Today `leads` (`leads/registration.py`) registers `key="lead"` and `contacts` (`contacts/registration.py`) registers `key="contact"`, each pointing at its own `create_lead_from_email`/`create_contact_from_email` helper — but the Inbox view code itself has no hardcoded knowledge of either; if neither app were installed, the Inbox would simply show rows with no action buttons.

### Fetch hook registry (`fetch_hooks.py`) — "what to do while fetching"

Separate from the action registry: `register_incoming_mail_fetch_hook(get_config, get_allowed_senders, matches_filters, create_record, is_duplicate_message=None)` lets an app plug into the periodic fetch task itself (per-mailbox allow-list filtering + auto-create), consulted from `tasks.py`'s `fetch_emails_to_incoming_mail`:

- `resolve_fetch_hook_for_mailbox(mail_config)` returns the first registered hook whose `get_config()` claims that mailbox (non-`None`) — only one hook "owns" a given mailbox for filtering/auto-create, same semantics as the single `EmailToLeadConfig` per mailbox before this registry existed.
- `any_hook_reports_duplicate(message_ids)` is the exception — it's consulted across **every** registered hook regardless of which one owns the mailbox, since dedup-checking is cheap and additive (two CRM apps' dedup records should both count).
- `leads` registers here too (`EmailToLeadConfig.create_as` picks `"lead"` or `"contact"` — a simple either/or per mailbox config, not a combined mode) so the existing automatic pipeline and the new interactive Inbox buttons both end up calling the same underlying `create_lead_from_email`/`create_contact_from_email` helpers.

### Deleting incoming mail (never-refetch without piling up rows)

Deleting an `IncomingMail` row from the Inbox is a **genuine hard delete** — `InboxDeleteView` is a thin `HorillaSingleDeleteView` subclass (same generic confirm-modal flow as every other delete view in the codebase, e.g. `EmailToLeadConfigDeleteView`), and the row (plus its attachments, via cascade) is actually removed. Nothing is soft-deleted or left behind to accumulate indefinitely.

That raises an obvious problem: the periodic fetch task would just recreate the same message on its next poll. This is solved by a **separate, intentionally tiny** table instead of a `is_deleted` flag on `IncomingMail` itself:

- `DeletedIncomingMessageId` stores just `message_id` (unique) + `deleted_at`.
- `signals.py`'s `remember_deleted_message_id` (`pre_delete` on `IncomingMail`) writes a tombstone **before** the row is actually destroyed — this fires regardless of which code path deletes the row (this view, Django admin, a shell command), so "delete" stays permanent everywhere, not just from the Inbox UI.
- `tasks.py`'s duplicate check (`_is_duplicate_message`) consults `DeletedIncomingMessageId` first, before falling back to `any_hook_reports_duplicate`.

**Windowing, so neither table grows forever:**

- `TOMBSTONE_RELEVANCE_WINDOW = timedelta(days=7)` (defined in `models.py`, next to `DeletedIncomingMessageId`). The fetch task only ever searches a short recent window — a message older than this can never be seen again by a poll no matter what, so there's no point tombstoning it, and no point keeping an existing tombstone around past this point either.
- `remember_deleted_message_id` skips creating a tombstone at all if the deleted message's `received_at` is already older than the window — deleting an old message is simply a hard delete with nothing further needed, since it was never going to be re-fetched anyway.
- `tasks.py`'s `prune_expired_deleted_message_ids` (Celery task, scheduled daily at 03:00 via `celery_schedules.py`'s `prune-expired-deleted-message-ids-daily` entry) deletes any `DeletedIncomingMessageId` row whose `deleted_at` is older than the same window.

### Inbox views (`views/inbox.py`)

Mirrors the rest of the app's settings-screen conventions (same shape as `MailHistoryView`/`MailHistoryListView`):

- `InboxView` / `InboxNavbar` / `InboxListView` — settings shell, navbar, and list (`model = IncomingMail`, ordered `-received_at`). Row actions combine the dynamic CRM actions from `get_incoming_mail_actions()` with a static **Delete** action.
- Per-row action visibility: every registered action **always shows**, and is **disabled** (never hidden) once it is blocked — already converted on this row, or the registering app's `already_exists_check` says this sender already has a record. The tooltip names which conversion is unavailable. `_is_action_blocked` takes an optional `_cache` dict so the same (action, row) check runs once per page render.
- `InboxRunActionView` — single generic confirm/execute endpoint for any registered action, keyed by `pk` + action `key`; looks the action up via `get_incoming_mail_action(key)`, checks its `permission`, renders `warning_check`'s output (if any) on the confirm step, and calls `handler` on submit. Requires an HTMX request. The lead action is extended by `horilla_crm.leads.view_extensions.InboxAddAsLeadExtension`: the confirm step asks for an owner and whether to assign using rules, then `create_lead_from_email` uses that choice. See [mail to lead](../../../horilla_crm/leads/mail_to_lead.md).
- `InboxPreviewView` — full message detail modal. Splits attachments into inline-image vs. regular-file lists; `_was_embedded_in_body(attachment)` checks whether the attachment's actual file URL appears in the (already `cid:`-resolved) body, rather than trusting the stored `is_inline` flag alone — an attachment can be legitimately flagged inline by its `Content-Disposition` yet never actually be referenced in the body, in which case it should still show as a visible/downloadable attachment.
- `InboxDeleteView` — see [Deleting incoming mail](#deleting-incoming-mail-never-refetch-without-piling-up-rows) above.

Settings menu: **Mail** section now has **Outbox** (renamed from "Mail History" — it only ever showed outgoing `HorillaMail` rows; label-only change, URL/view unchanged) followed by **Inbox** (`mail.view_incomingmail` permission).

### Fetch task notes (`tasks.py`)

- `fetch_from_imap` / `fetch_from_outlook`: open the mailbox connection, list candidate messages, and isolate each message's processing in its own try/except so one malformed message can't abort the whole mailbox's run; IMAP connections are released via `try`/`finally` regardless of outcome.
- The subject, sender name and Cc are decoded from RFC 2047 text (`_decode_mime_header`) when fetched.
- Bounce notices (`mailer-daemon` / `postmaster` senders or `multipart/report`) are used to mark the matching outbox mail as Bounced and are then skipped, so they are not saved in the Inbox (see [Bounce handling](#bounce-handling)).
- CC recipients are captured and stored (`IncomingMail.cc`); inline `cid:` image references in HTML bodies are rewritten post-save to the real attachment URLs (`_resolve_inline_cid_images`).
- Non-UTF-8 charsets are handled explicitly when decoding MIME parts (`_decode_part_payload`) rather than assuming UTF-8.
- `use_ssl`/`use_tls` are read from the mailbox's own `HorillaMailConfiguration` fields rather than hardcoded.

---

## Bounce handling

A mail goes to `bounced` in four ways:

1. `services.py` `_find_undeliverable`: the recipient's domain has no MX/A record (checked before sending).
2. `services.py` `_mailbox_rejection(address, from_email)`: before sending, the recipient's own mail server is asked with `RCPT TO` (nothing is sent). A permanent rejection (550, 551, 553 or 554) marks the mail bounced with the server's reply. An unreachable server or blocked port 25 returns `""`, so sending is never held up.
3. `smtplib.SMTPRecipientsRefused` while sending.
4. A Delivery Status Notification read later: `tasks.py` `_failed_recipients_from_bounce(msg)` returns the failed recipients and reason for permanent failures (`Action: failed`, or `X-Failed-Recipients` on a plain bounce that is not a delay notice). `_mark_mails_bounced_from_dsn(msg)` matches each address to the latest mail in `sent`, `delivered` or `opened` status sent in the last 7 days (`to` contains the address) and sets `bounced`, `bounced_at` and the server's reason in `mail_status_message`.

`process_email_message` calls `_mark_mails_bounced_from_dsn` on each fetched message, then skips it when `_is_bounce_notification` is true. The Celery task `check_mail_bounces` (`celery_schedules.py` entry `check-mail-bounces-every-minute`, every minute) scans the inbox of every active incoming `type="mail"` configuration (IMAP, read-only) for `mailer-daemon` and `postmaster` messages from the last 3 days, independent of the inbox fetch and of any Lead/Contact hook. It returns `{"checked": 0}` without connecting unless a mail was sent, delivered or opened in the last 3 days.

---

## Scheduler (`scheduler.py`)

Registers APScheduler / Celery beat entries for mailbox sync or retry queues (implementation-specific—read module).

---

## Open tracking (`services.py`, `views/core/track.py`)

Outbound HTML from **`HorillaMailManager.send_mail()`** appends a 1×1 tracking pixel when the body is HTML:

1. **`reverse("mail:track_open", kwargs={"uid": str(mail.tracking_uid)})`** — built via `horilla.urls.reverse` (not `django.urls`).
2. **`SITE_URL`** from settings, or the current request's absolute URI (honours `X-Forwarded-Host` / `X-Forwarded-Proto` for ngrok and reverse proxies).
3. An invisible `<img>` tag is appended to the HTML body before SMTP send.

**`TrackOpenView`** (`mail/track-open/<uuid:uid>/`, name `mail:track_open`):

- Public GET endpoint (no login).
- Looks up `HorillaMail` by `tracking_uid`.
- A direct visit (`Sec-Fetch-Dest` of `document`, `iframe` or `frame`) is a 404 and does not count as an open. The pixel is only meant to load as an image inside the message.
- A logged-in user who sent the mail (`send_by` or `created_by`) previewing it in Horilla is a self-open and does not set `opened_at`.
- On the first real open: sets `opened_at`, updates `mail_status` to `"opened"`, saves.
- Returns a transparent GIF via **`horilla.web.HttpResponse`** (`content_type="image/gif"`). The outgoing-server form requires add permission.

Model fields involved: `HorillaMail.tracking_uid` (UUID, set on create), `opened_at`, and `mail_status` choice `"opened"`.

---

## Mail servers list (`views/server_actions.py`)

`MAIL_SERVER_ACTIONS` is a list of row actions (`actions`, not a rendered `action_method`) shared by the incoming and outgoing server lists, so the list hides the Actions column when no row has a button the user may use. Refresh Token and Login (Outlook only, hidden on other types via `hidden_if`) and Send Test Mail (hidden unless `mail_channel == "outgoing"`) need `mail.view_horillamailconfiguration`. Edit and Delete are shown disabled (`disabled_if`, `keep_disabled`) when the user lacks `change_horillamailconfiguration` / `delete_horillamailconfiguration`. `HorillaMailConfiguration` provides `get_test_email_url()`, `get_outlook_refresh_url()` and `get_outlook_login_url()` for the buttons. The server-type selection and new-server button use `mail.add_horillamailconfiguration`.

---

## Mail templates list & preview

### `MailTemplateListView`

- Gated by **`mail.view_horillamailtemplate`**.
- Title column `col_attrs` load the detail modal only when the user has that view permission (pointer/HX attrs omitted otherwise).
- Row actions use the correct permission codenames (`change_horillamailtemplate`, `delete_horillamailtemplate`).

### `MailTemplateCreateUpdateView`

The decorator lets in a user with `mail.add_horillamailtemplate` or `mail.change_horillamailtemplate`. `dispatch()` then requires `change` when a `pk` is in the URL and `add` otherwise, and returns `403.html` as a modal when the fitting permission is missing. A user with only the change permission can edit templates.

### Record-linked mail access (`views/core/access.py`)

`record_or_mail_permission_required(perms)` is a `dispatch` decorator used by the schedule (`add_horillamail` / `add_own_horillamail`), add/remove recipient (`change_horillamail` / `change_own_horillamail`), recipient suggestion and draft preview (`view_horillamail` / `view_own_horillamail`) views and the template preview, content, select and save-as views. It allows a superuser. For mail linked to a record it allows only anyone who may change that record (`check_record_change_access`): a mail model permission does not open a record the user cannot change, and the response is `403.html` (403) otherwise. For mail not linked to a record it allows anyone with one of the given mail model permissions. Compose (`form.py`), reschedule, preview, drafts, recipients and the Insert Fields picker (`generics/views/field_selection.py`) follow the same rule, and so does delete of a record mail. The record comes from `model_name` + `object_id` in the request, or from the draft's `content_type` / `object_id` for a `pk`. A user who can change a lead, contact or opportunity can therefore send, schedule and template mail from its Email tab without mail permissions. Mail not linked to a record still needs the mail model permissions. The template views accept `mail.view_horillamailtemplate`.

### Preview (`views/core/preview_draft.py`)

- Preview renders **`rendered_subject` / `rendered_body`** when present, otherwise a fresh render; HTML is passed through **`sanitize_html`** before display.
- Access checks ensure the user can only preview drafts/messages they are allowed to see (IDOR guard on the mail row).
- Template-error / XSS false positives surface via `mail_preview_error.html` rather than treating safe content as blocked.

---

## Scheduled exports (`ExportSchedule`)

**Changed in v1.20.0 (week of 2026-12-07, commit `abf7b33dc`).** Scheduled exports used to live in `horilla.contrib.core` (model, views, URLs, Celery tasks, email code). They only exist to email a file, so the whole feature moved into this app. Core no longer knows about `ExportSchedule`; the Export page gets its Schedule button and its list of scheduled exports from mail through the html registry and a view extension, so core behaves the same when mail is not installed.

### Model (`models.py`, table `mail_exportschedule`)

`ExportSchedule(HorillaCoreModel)` — same fields as the old core model plus delivery and status fields.

| Field | Type / notes |
|-------|--------------|
| `user` | FK to `AUTH_USER_MODEL`, `CASCADE`, `related_name="export_schedules"` |
| `modules` | `JSONField`, list of model class names, e.g. `["Employee", "Department"]` |
| `fields` | `JSONField(default=dict, blank=True)`, `{model_name: [field_name, ...]}`; an empty or missing entry exports all exportable fields of that model |
| `export_format` | `csv`, `xlsx` or `pdf` (max length 5) |
| `frequency` | `daily`, `weekly`, `monthly`, `yearly` |
| `day_of_month` | `PositiveSmallIntegerField`, null — monthly |
| `weekday` | `CharField(9)`, choices `DAY_CHOICES`, null — weekly |
| `start_date`, `end_date` | `DateField`, null; a schedule is active from `start_date` through `end_date` (open ended when null) |
| `yearly_day_of_month`, `yearly_month` | `PositiveSmallIntegerField`, null; month choices 1-12 — yearly |
| `last_run` | `DateField`, null — last **successful** run |
| `mail_server` | **New.** FK to `HorillaMailConfiguration`, `on_delete=SET_NULL`, null/blank, `limit_choices_to={"mail_channel": "outgoing"}`, `related_name="export_schedules"` |
| `last_status` | **New.** `success` / `failed`, null |
| `last_error` | **New.** `TextField(blank=True, default="")` — error text of the last failed run |
| `last_attempt` | **New.** `DateField`, null — date of the last run attempt, success or failure |

`mail_server` is nullable only so existing rows migrate safely; `clean()` makes it mandatory for every create or edit.

Model helpers:

- `is_usable_mail_server(server, company)` (staticmethod): true only for an **active outgoing** server whose `company_id` is `None` (global) or the schedule's company.
- `clean()`: raises `ValidationError({"mail_server": "Select a mail server."})` when none is set, and `"Invalid mail server selected."` when it is not usable. It is deliberately **not** called from `save()`: the Celery task saves with `update_fields` after every run, which must keep working for legacy schedules still waiting for a server.
- Display helpers used by the list and detail views (`PROPERTY_LABELS` maps `module_names_display` to "Modules", `last_executed` to "Last Executed On", `frequency_display` to "Schedule Details"):
  - `mail_server_display()` returns the server's `from_email`, or "Not set".
  - `last_status_display()` returns "Success", `-` when never run, or for a failure a `<span title="<last_error>">Failed</span>` so the error shows as a tooltip.
  - `module_names_display()` returns the modules' verbose names comma-separated (ignores anything that is not a list).
  - `last_executed()` returns `last_run` or "Not run yet".
  - `frequency_display()` returns "Every day", "Every Monday", "Day 5 of every month", `d/m` for yearly (or "Yearly"), plus a "From: ... to ..." line.
- URL helpers: `get_detail_url()` -> `mail:schedule_export_detail_view`, `get_edit_url()` -> `mail:schedule_modal`, `get_delete_url()` -> `mail:schedule_export_delete`.

The admin registers `ExportSchedule` (`mail/admin.py`).

### Migrations

Run `migrate` once. `mail.0011`-`0014` and `core.0019` ship together, and core needs `0017` and `0018` first.

| Migration | Purpose |
|-----------|---------|
| `mail/0011_exportschedule` | Adds the model to mail's migration **state** only, still on table `core_exportschedule`; no database operation |
| `mail/0012_exportschedule_mail_server_status` | Adds `mail_server`, `last_status`, `last_error`, `last_attempt` (nullable or defaulted) |
| `mail/0013_exportschedule_table_and_content_type` | `AlterModelTable` to `mail_exportschedule` (renamed in place, ids kept); moves the `django_content_type` row from `core` to `mail` in place so role, group, user and field permissions and notifications keep pointing at it; re-points `RecycleBin.model_name` from `core.exportschedule` to `mail.exportschedule` so restoring a deleted schedule still works. Reversible |
| `mail/0014_populate_exportschedule_mail_server` | Data migration: gives each schedule without a server the company's primary outgoing server, else the company's oldest active outgoing server, else a global one (primary first, then oldest), else leaves it empty. Schedules that already have a server are untouched, so running twice changes nothing. Separate on purpose (PostgreSQL pending trigger events). Declares `run_before = [("core", "0019_remove_exportschedule")]` |
| `core/0019_remove_exportschedule` | `SeparateDatabaseAndState` / `DeleteModel` — removes the model from core's state only, no table dropped. Core does not depend on mail; without mail it just removes the model from state |

Permission codenames are unchanged, but the permission strings change from `core.view_exportschedule` to `mail.view_exportschedule` (and so on).

### Wiring into the Export page

- Core's `export/export_view.html` renders the `export_actions` slot beside the Export button and the `export_footer` slot below the form (both slots are documented in `horilla/registry/asset_registry.py`). When nothing is registered for `export_footer`, the Quick Tips panel is shown — the page without mail.
- `templates/inject_html/schedule_button.html`: the **Schedule** button, `hx_post` to `mail:schedule_modal`, target `#modalBox`, `hx_include="[name=module], [name=export_format], [name^='expo_']"` so the selection travels in a POST body (a long column list would break a URL; fixed in `9c78771ea`).
- `templates/inject_html/schedule_section.html`: the Scheduled Exports list with its reload button (`#reloadScheduleListButton`).
- `view_extensions.py`: `ExportViewExtension` (`_inherit_view = "horilla.contrib.core.views.export_data.ExportView"`) adds `scheduled_exports` — `ExportSchedule.objects.filter(user=request.user).order_by("-created_at")` — to the page context. `apps.py` loads `view_extensions` at startup.
- `field_management/extensions/custom_fields_view.py` now extends `horilla.contrib.mail.export_schedule_provider.ScheduleExportProvider` to add `cf_` columns.

### URLs (namespace `mail`, prefix `mail/`)

| Name | Path | View |
|------|------|------|
| `schedule_modal` | `schedule-modal/` | `ExportScheduleModalView` |
| `schedule_create` | `schedule-create/` | `ExportScheduleCreateView` |
| `schedule_export_list` | `schedule-export-list/` | `ScheduleExportListView` |
| `schedule_export_delete` | `schedule-export-delete/<int:pk>/` | `ScheduleExportDeleteView` |
| `schedule_export_detail_view` | `schedule-export-detail-view/<int:pk>/` | `ScheduleExportDetailView` |

These replace the five `core:schedule_*` routes, which are removed.

### Views (`views/export_schedule.py`)

All five views are `htmx_required` and need `core.can_view_horilla_export` (`permission_required_or_denied`; the delete view uses `modal=True`).

- **`ExportScheduleModalView`**: `GET ?id=<pk>` opens a saved schedule (only the user's own: `ExportSchedule.objects.get(pk=..., user=request.user)`; otherwise an error message "Schedule not found." and a script that closes the modal and clicks `#reloadScheduleListButton`). `POST` opens a new one from the Export page selection (`module`, `export_format`, `expo_<Model>_field`, optional `frequency`, default `daily`; default format `xlsx`). With no module the response is "Please select at least one module before scheduling." plus a reload/close script, a GET carrying `module` parameters still opens a new schedule. The company is the schedule's own company when editing, else `get_active_company(request)`. The mail server dropdown comes from `build_mail_server_context`; when **no outgoing server exists** the response is the popup `export_schedule/schedule_mail_config_popup.html` instead of the modal. Otherwise `export_schedule/schedule_modal.html` renders with `schedule_modules` (from `build_schedule_modules_context`), weekdays, days 1-31 and months.
- **`ExportScheduleCreateView.post`**: creates, or updates when `schedule_id` is posted (again only the user's own; company is then the schedule's company). Validation, collected into `field_errors`:
  - `start_date` required, `YYYY-MM-DD`, not in the past ("Start date cannot be in the past.", "Invalid date format.").
  - `end_date` optional, not before `start_date` ("End date must be after start date.").
  - weekly requires `weekday`; monthly requires `day_of_month`; yearly requires both `yearly_day_of_month` and `yearly_month` (this one is a non-field error).
  - `mail_server` must be a digit id; the server is looked up with `HorillaMailConfiguration.all_objects` (not limited to the company's servers) and run through `ExportSchedule(company=company, mail_server=server).clean()`, so another company's server, an inactive or an incoming one reports "Invalid mail server selected." and a missing one "Select a mail server.".
  - On success an edit saves the modules, fields, frequency fields, dates and `mail_server`, **sets `last_attempt = None`** (a saved edit gets a fresh attempt even if it failed today) and `updated_by`, then answers with a script that closes the modal and clicks `#reloadScheduleListButton`, `#reloadButton` and `#reloadMessagesButton`. Messages: "Scheduled export created successfully." / "Scheduled export updated successfully.".
  - On any error it re-renders `schedule_modal.html` with `field_errors` / `non_field_error`, the posted selection and the posted server preselected. A failed edit keeps editing the same schedule (`schedule` and `schedule_id` stay set), so a retry updates it instead of creating a duplicate. If no outgoing server exists at that point the popup is rendered.
- **`ScheduleExportListView`** (`HorillaListView`, `view_id="Schedule_Export_List"`): columns Modules, Export Format, Frequency, Schedule Details, Mail Server, Last Executed On (`last_run`), Last Status. Clicking the Modules cell opens the detail modal with `?instance_ids=` from the session's ordered ids; actions Edit (`{get_edit_url}?id={id}`) and Delete.
- **`ScheduleExportDeleteView`** (`HorillaSingleDeleteView`): after delete answers with a script that clicks `#reloadScheduleListButton`, closes the detail modal and reloads messages.
- **`ScheduleExportDetailView`** (`HorillaModalDetailView`, title "Scheduled Export Details"): queryset is `ExportSchedule.all_objects.filter(user=request.user)` narrowed to the session's ordered ids. Body shows Modules, Export Format, Frequency, the field matching the frequency (weekday / day of month / yearly month + day), start and end dates, Mail Server, Last Executed On, Last Status, and **Last Error only when the last run failed**. Edit and Delete actions.

### Engine (`export_schedule_provider.py`)

- `ScheduleExportProvider(View)`: the extension seam. Default `get_extra_fields(model)` returns `[]`, default `export_model_data(...)` calls the module-level `export_model_data`. Apps extend it with `_inherit_view` (Custom Fields adds `cf_` columns). It is never dispatched through `as_view()`. `get_schedule_export_provider()` returns an instance with extensions applied (`resolve_view_class`).
- `build_schedule_modules_context(module_names, saved_fields)`: builds the column picker. Unknown model names are skipped; each field carries `name`, `label`, `checked` (checked when there is no saved selection for the module or the name is in it); extra fields from the provider are appended; each module has `all_checked`.
- `generate_export_files(module_names, export_format, user=None, fields_by_model=None)`: for each model gets the queryset through core's `get_export_queryset(user, model)`; a model the user may not export is skipped (warning logged); a model that raises is logged and skipped. Returns a list of `(filename, BytesIO)`.
- `export_model_data(model, export_format, ...)` builds `<Model>_export.csv|xlsx|pdf` through core's streaming helpers (`stream_export_to_csv`, `stream_export_to_xlsx`, `stream_export_to_pdf`); an unknown format returns `(None, None)`. `get_content_type(format)` maps to `text/csv`, the OOXML spreadsheet type, `application/pdf`, else `application/octet-stream`.
- The generic helpers (`get_export_queryset`, `iter_export_rows`, `is_exportable_field`, `get_model_by_name`, the stream functions) stay in `horilla.contrib.core.views.export_data` and are unchanged.

### Mail server selection (`export_schedule_utils.py`)

- `ExportMailError`: raised when no server can send, or the send is not accepted.
- `get_outgoing_mail_servers(company)`: active `mail_channel="outgoing"` servers of the company plus global (company-less) ones, ordered `-is_primary, created_at, pk`. Uses `all_objects` on purpose because the default manager hides global servers from a request with a company and the task has no request.
- `get_default_export_mail_server(company)`: company primary, else company oldest, else global primary, else global oldest; `None` when none.
- `resolve_export_mail_server(company, preferred=None)`: the saved server if still usable, else the default.
- `build_mail_server_context(company, saved_server=None, posted_id=None)`: returns `mail_servers` and `selected_mail_server_id`; preselection order is the posted id, the saved server (if still usable), then the default.

### Celery tasks (`export_schedule_tasks.py`)

`mail/tasks.py` imports the three tasks, because Celery autodiscovery only imports `tasks.py`. Task names changed to the `horilla.contrib.mail.tasks.` prefix:

- `process_scheduled_exports` — beat entry `process-scheduled-exports` in `mail/celery_schedules.py`, **every 10 seconds** (the core beat entry was removed). Selects schedules with `start_date <= today` and `end_date` null or `>= today`. A schedule with `last_status == "failed"` and `last_attempt == today` is **not retried** the same day; otherwise `should_run_schedule` decides and `execute_scheduled_export.delay(id)` is queued. Returns `"Processed N schedules"`.
- `should_run_schedule(schedule, current_date, current_weekday)`: never run -> `check_frequency_match`. Otherwise daily needs at least 1 day since `last_run`; weekly needs at least 7 days and today's weekday equal to `weekday`; monthly needs a later calendar month than `last_run` and today's day equal to `day_of_month`; yearly needs a later year and today's day/month equal to the yearly fields. `check_frequency_match` is the first-run check (daily always true; weekly/monthly/yearly match the configured day). Note a month shorter than `day_of_month` (e.g. 31) never matches.
- `execute_scheduled_export(schedule_id)`: returns silently if the schedule is gone; skips (no email, no status) if the owner no longer has `core.can_view_horilla_export`; builds files with `generate_export_files`; if none were generated it only logs an error and returns (status unchanged); otherwise calls `send_export_email(... mail_server=schedule.mail_server)` and on success saves `last_run`, `last_attempt` = today, `last_status="success"`, `last_error=""`. Any exception goes to `record_export_failure`.
- `record_export_failure(schedule, error)`: stores `last_status="failed"`, `last_error` (the message, or the exception class name), `last_attempt` = today, leaving `last_run` alone so the schedule is not counted as done, then creates a notification for the owner "Scheduled export failed: <message>" (through `horilla.contrib.notifications.methods.create_notification`). Bookkeeping errors are logged and never mask the original error.
- `send_export_email(user, export_format, export_files, modules, company=None, mail_server=None)`: resolves the server with `resolve_export_mail_server`; if none, raises `ExportMailError("No outgoing mail server is available. Open the schedule and select a mail server.")` (the backend would otherwise fall back to localhost and drop the mail). Sets `_thread_local.from_mail_id = server.pk`, opens a `HorillaDefaultMailBackend` connection with `fail_silently=False`, sends an HTML mail "Scheduled Export - <timestamp>" to `user.email`. One file is attached as is; several are zipped into `export_<format>_<timestamp>.zip`. A falsy `send()` result raises `ExportMailError("The mail server did not accept the email (...)")`. Thread-local `request` and `from_mail_id` are always cleaned up.
- `cleanup_old_schedules`: deletes schedules whose `end_date` is more than 30 days in the past and returns `"Deleted N expired schedules"`. Not given a beat entry in the changed files.

### Upgrade notes

- URL names `core:schedule_*` are now `mail:schedule_*`; Celery task names are now `horilla.contrib.mail.tasks.*`; permission strings are `mail.view_exportschedule` etc. Update anything that used the old names.
- A schedule that still has no mail server after `0014` stays empty until an admin picks one on its page; its runs are recorded as failed until then.

### Tests

`horilla/contrib/mail/test_export_schedule.py` (moved from `core/tests/test_export_schedule_mail.py` and extended) covers the server rules (required; company and global outgoing pass; other company, incoming and inactive rejected; partial save without a server), default server choice, resolving a saved server, the `0014` data migration (primary, oldest, per company, global fallback, stays empty, existing choice kept, idempotent), the modal (preselection, saved server on edit, popup without a server, closed modal with no module, GET opens a new schedule) and create/edit (saves the server, requires one, rejects another company's server, keeps the same schedule after a failed edit, allows a retry).

---

## Typical flows

1. Admin configures **outgoing** server → the mail backend selects a configuration
   scoped to the **active company** with `mail_channel="outgoing"` (preferring the
   primary), not an unrelated or first-global row.
2. **HorillaAutomation** with `delivery_channel=mail` renders **`HorillaMailTemplate`** with context from triggering instance → `HorillaMail` row created → Celery sends SMTP (pixel injected when HTML).
3. User composes one-off mail from record detail → same models, different view.
4. Recipient opens the message → browser loads the pixel → `TrackOpenView` records the first open.
5. Admin configures an **incoming** mailbox → `fetch_emails_to_incoming_mail` (Celery, every minute) persists each new message as `IncomingMail`; any registered fetch hook (e.g. `leads`' `EmailToLeadConfig`) additionally applies its own filters and auto-creates a Lead or Contact per its `create_as` setting.
6. A user opens **Inbox**, reviews a fetched message, and clicks **Add as Contact** / **Add as Lead** on a row — same underlying create/dedup helpers as the automatic pipeline, just triggered interactively via `InboxRunActionView`.
7. A user deletes a message from the Inbox → hard-deleted immediately; a small `DeletedIncomingMessageId` tombstone (pruned after `TOMBSTONE_RELEVANCE_WINDOW`) stops it from being silently refetched on the next poll.

---

## Outbox ordering

`MailHistoryListView` orders by `Coalesce(sent_at, scheduled_at, created_at)` descending, then `-created_at`, so scheduled and draft mails without a sent time do not sink to the bottom.

---

## Delivery channel

`registration.py` registers `MailChannel` (`delivery.py`, key `mail`, label "Send as Mail") with `horilla.registry.delivery`. Automations call `MailChannel.send` through that registry. Mail history navbar text uses the product name from the branding module.

---

## Insert Fields modal

`HorillaFieldSelectionView` (`horilla/contrib/generics/views/field_selection.py`, URL `generics:field_selection`, shared with notification templates) lists a model's fields for the template editor; its context carries `model_fields`, `foreign_key_fields` and `reverse_relation_fields`. Fields that aren't model columns are appended to `model_fields` by an `_inherit_view` extension (entries with `name`, `verbose_name`, `field_type`, `template_syntax`, `is_foreign_key`, `is_relation`); their `template_syntax` uses the generic `extension_field` filter, e.g. `{{ instance|extension_field:"cf_1" }}` — see [field_filters.md](../generics/templatetags/horilla_tags/field_filters.md#group-9-extension-supplied-fields).

---

## Related documentation

- Automations delivery: [../automations/automations.md](../automations/automations.md)
- Notifications (parallel channel): [../notifications/notifications.md](../notifications/notifications.md)
- Generic delete flow (`HorillaSingleDeleteView`): [../generics/views/delete.md](../generics/views/delete.md)
- CRM auto-pipeline that plugs into this app's registries: [Mail to Lead / Contact](../../../horilla_crm/leads/mail_to_lead.md), [Mail to Contact](../../../horilla_crm/contacts/mail_to_contact.md)

## Changes in v1.21.1 (week of 2026-12-28)

- `is_valid_mail_config` (`views/core/base.py`) returns False for a non-numeric, oversized or unknown `from_mail` id. Send, Schedule, Preview and Save as Draft check it and show "Please select a valid mail configuration."
- Save as Draft no longer falls back to the primary server when the submitted id does not exist.
