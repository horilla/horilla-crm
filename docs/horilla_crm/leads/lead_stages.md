# Lead stages (`LeadStatus`)

Pipeline stages for leads. Configured under **Settings → Leads → Lead Status** and during **Initialize Database** step 5.

Each stage has a **`stage_type`** (`open`, `won`, `lost`). The old stored `is_final` field is gone; `is_final` remains only as a read-only property. Existing databases need the custom migration described in [Upgrading](#upgrading-custom-migrations).

---

## Stage types (`LeadStatus.stage_type`)

| `stage_type` | Label | Meaning |
|--------------|-------|---------|
| `open` | Open | A step of the funnel. Reordered freely. |
| `won` | Converted | The stage a lead moves to on conversion. **One per company.** |
| `lost` | Lost | Where a lead ends when marked lost (with a reason). |

- `LeadStatus.is_final` is a property: `True` when `stage_type == "won"`. Its setter maps `True` to `won` and `False` to `open` (only when it was `won`). Do not filter on it in queries; filter on `stage_type`.
- The stage list keeps an **Is Final Stage** column (`is_final_col`, computed from the type; the list's column chooser is off, `list_column_visibility = False`), next to Order, Name, Probability and Stage Type.
- Order is always open stages, then the Converted stage, then Lost stages. `LeadStatus.save()` calls `_reorder_all_statuses()` to keep that; `UpdateLeadStageOrderView` only moves open stages and `_ensure_final_stages_last()` re-appends Converted and Lost.
- Saving a stage as `won` turns the company's previous `won` stage into `open`; if more than one `won` stage somehow exists, only one stays `won`. Deleting the `won` stage makes the last remaining stage `won` (`handle_bulk_delete`).
- A new stage saved as `open` with probability 0 is stored as `lost`.
- `get_next_order_for_company()` returns the next order after the open stages.
- The stage form (`LeadStatusForm`, field order name, probability, order, stage type) hides **Order** when the type is Converted or Lost, also when the form opens on such a stage (`ToggleOrderFieldView` returns the partial; `show_order_field` is false for `won` and `lost`). Order is not required on the form.
- The lead create/edit forms offer every stage except `won` (`LeadStatus.objects.exclude(stage_type="won")`), so Lost can be chosen but not Converted.

---

## Default stages constant

**`DEFAULT_LEAD_INIT_STAGES`** lives in `horilla_crm/leads/models/base.py` (exported from `horilla_crm.leads.models`).

Each entry is a dict: `name`, `order`, `probability`, `stage_type`. Names use **`gettext_lazy`** for translation.

| Order | Name | Probability | Stage type |
|-------|------|-------------|------------|
| 1 | New | 10 | `open` |
| 2 | Contacted | 30 | `open` |
| 3 | Qualified | 60 | `open` |
| 4 | Proposal | 80 | `open` |
| 5 | Convert | 100 | `won` |
| 6 | Lost | 0 | `lost` |

### Where the constant is used

| Consumer | Purpose |
|----------|---------|
| `LoadLeadStagesView` | Default template in init modal; signature comparison for “copy from other company” |
| `CustomStagesFormView` | Seed unique stage names when building custom form |
| `LoadLeadStagesView`, `CustomStagesFormView`, `SaveCustomStagesView`, `CreateStageGroupView` | The wizard rows still carry an "is final" tick; `stage_type_for(is_final, probability)` (`views/custom_stage.py`) saves it as `won` when ticked, `lost` at 0%, else `open` |
| `ensure_default_lead_stages_on_go_home` | Create stages when [Go To Home](../../horilla/contrib/core/initialize_database.md) skips the wizard |

Import:

```python
from horilla_crm.leads.models import DEFAULT_LEAD_INIT_STAGES, LeadStatus
```

Do not duplicate the stage list in views or signals — change **`DEFAULT_LEAD_INIT_STAGES`** only.

---

## Initialize Database flow

1. After company creation, **`company_created`** → HTMX loads `leads:load_lead_stages`.
2. User picks default stages, copies from another company, or defines custom stages.
3. **`CreateLeadStageGroupView`** saves rows and sends **`lead_stage_created`**.
4. When `initialization=True`, the opportunity init step is shown next.

### Go To Home shortcut

If the user clicks **Go To Home** on Role, Lead Stages, or Opportunity Stages (after user + company exist), **`initialize_database_go_home`** creates default lead stages when none exist. See [initialize_database.md](../../horilla/contrib/core/initialize_database.md).

---

## Settings UI

| View | Role |
|------|------|
| `LeadsStageView` | Shell — [settings list shell](../../horilla/contrib/core/settings_list_shell.md) |
| `LeadStageNavbar` | Navbar + filters |
| `LeadStageListView` | List of stages |
| `LeadStatusForm` / delete views | CRUD. The create/edit form needs the add or change permission (either opens it) |

Settings shell: `template_name = "settings/settings_list_shell.html"`, `view_id = "leads-status-view"`.

---

## Lost reasons (`LostReason`)

Settings → Lead → **Lost Reasons** (`leads/views/lost_reason.py`, menu entry needs `leads.view_lostreason`). The reasons are kept per company and offered when a lead is marked Lost.

| View | Role |
|------|------|
| `LostReasonView` | Shell (`view_id = "lost-reason-view"`) |
| `LostReasonNavbar` / `LostReasonListView` | Navbar and list (columns name, is_active); edit and delete row actions follow `change_lostreason` / `delete_lostreason` |
| `CreateLostReason` | Create and edit (`LostReasonForm`: name, is_active; names are unique per company, case-insensitive) |
| `LostReasonDeleteView` | Delete. Leads that used the reason keep their record; the reason is cleared (`Lead.lost_reason` is `SET_NULL`) |

- `LostReason.get_edit_url()` / `get_delete_url()` exist so the row buttons work (`leads:edit_lost_reason`, `leads:delete_lost_reason`).
- `DEFAULT_LOST_REASONS` (No response, Not interested, Budget, Chose a competitor, Bad timing, Wrong contact / not a fit, Duplicate or junk, Other) are created by `LostReason.ensure_defaults(company)` for a company that has none, and by the migration for every existing company.
- `Lead.lost_reason` is a nullable, non-editable foreign key; it is set by the Closed dialog and the Kanban Lost drop.
- The form views need no add permission just to open.

---

## Closing a lead: the Closed dialog

The lead pipeline ends with a single **Closed** pill (like opportunities) instead of one pill per ending stage. It opens `LeadCloseStageView` (`leads:close_lead_stage`, `views/close_stage.py`, template `lead_close_stage.html`), which needs `leads.change_lead` or `leads.change_own_lead`:

| Choice | Result |
|--------|--------|
| **Convert** (the `won` stage's name) | Closes the dialog and loads the existing conversion screen (`leads:convert_lead`). Disabled with a message when the user cannot convert (`_convert_action_hidden_if`). |
| **Lost** (the `lost` stage's name) | Asks for a reason from the company's active `LostReason` list; POST sets `lead_status` to the company's `lost` stage and stores `lost_reason`. |

POST refuses a converted lead ("A converted lead cannot be marked as lost."), a missing reason ("Please select a lost reason.") and a company with no `lost` stage ("No Lost stage is configured for this company."). The dialog shows the current stage and reason when the lead is already Lost.

---

## Signals

| Signal | Module | Role |
|--------|--------|------|
| `lead_stage_created` | `horilla_crm/leads/signals.py` | Post-save hook; drives opportunity init when `initialization=True` |
| `initialize_database_go_home` | `horilla.contrib.core.signals` | Listener: `ensure_default_lead_stages_on_go_home` |

---

## Kanban & detail pipeline

`stage_type` is a **LeadStatus / OpportunityStage** concept. Generics do **not** interpret it.

| Layer | Behavior |
|-------|----------|
| `HorillaKanbanView` | FK columns expose **`related_obj`** (the stage instance). Bulk column counts. |
| `LeadKanbanView` | `group_expand_fields = ("lead_status",)`, so every stage is listed even with no records. When grouped by `lead_status`, the `won` stage is a read-only **Converted** column (count of converted leads, a **View Converted Leads** button opening the `converted_lead` list). Dropping a card on Converted opens the Convert screen; dropping it on a `lost` column opens the Lost Reason form (`LeadLostReasonFormView`, `leads:lead_lost_reason`, one required Lost Reason field). The card stays in its column until the dialog is saved; dropping on its own column does nothing. Columns opt in with `data-drop-url`, `data-drop-target`, `data-drop-open`, so other Kanban views are unchanged. |
| `LeadGroupByView` | Also `group_expand_fields = ("lead_status",)`. When grouped by `lead_status`, drops `won` stage keys with one bulk `LeadStatus` query. |
| `HorillaDetailView` | Pipeline pills are dicts with **`related_obj`**; no `is_final` key from the base class. |
| `LeadDetailView` | `get_pipeline_choices()` keeps the open stages, then one **Closed** pill (`is_final=True`) whose `final_stage_action` opens the Closed dialog. When the lead is Lost, the pill shows the Lost stage in red (`get_pipeline_custom_colors()`) and the open stages are not shown as completed. |

The Converted Lead view type opens as a list (`_lead_default_layout()` resolves it from the view type, not the URL), with the Link Records action on its rows.

The lead and opportunity navbars no longer set `exclude_kanban_fields`.

### Lead cards: icons, title and three rows (v1.20.0)

`LeadKanbanView` and `LeadCardView` both set `show_subtitle = False`, so the card is a bold title plus detail rows, each with the icon declared in `Lead.FIELD_ICONS`:

| View | `columns` | Rows |
|------|-----------|------|
| `LeadKanbanView` (`Lead_Kanban`) | `title`, `email`, `contact_number`, `annual_revenue` | email, phone, annual revenue |
| `LeadCardView` (`leads-card`) | `title`, `email`, `lead_status`, `lead_source` | email, status, source |

Before `6cc13311a` the kanban listed `title`, `first_name`, `email`, `lead_source`, `industry`, `annual_revenue` and the card also `first_name`. A user can replace the kanban rows with **Kanban Card Fields** in the gear menu (saved per kanban view class on `KanbanPreference.card_fields`; up to 5 body fields). Full behaviour, the icon table for every CRM model and the `FIELD_ICONS` API: [kanban_card_fields.md](../kanban_card_fields.md).

### Converted leads are locked

`Lead.is_record_locked` is true for a converted lead, and permission checks honour it.

- The Related Lists tab stays on a converted lead but is read-only: no Add button, header actions, custom buttons or row actions (`LeadRelatedLists._is_read_only()`); clicking a row still opens the related record.
- Cadence enrolment and removal are refused for a locked record (`can_change_record` returns `False`; the Enroll button is hidden).
- The Potential Duplicates tab of a locked record has no checkboxes and no **Merge Selected**; the merge compare, summary and final steps refuse a locked main or selected record with "A locked record, such as a converted lead, cannot be merged." (`has_locked_record`, `LOCKED_MERGE_MESSAGE`).
- `LeadsDetailTab.get_non_editable_fields()` adds `lead_owner` when the lead's assignment rule locks the owner (`assignment.owner_lock`). The Details tab, inline edit and phone edit form all read this method; extensions override it and call `super()` to add names.

---

## Lead convert extension points

`LeadConversionView` (`leads/views/lead_conversion.py`) keeps its steps as public methods so an extension (`_inherit_view`) can override any of them:

| Method | Purpose |
|--------|---------|
| `get_missing_convert_targets()` | Labels of the records (Accounts, Contacts, Opportunities) the user cannot create; any label stops the conversion before the form opens. Reads `lead_core.missing_convert_targets` at call time, so an `_inherit_mixin` patch of that function also reaches the view. |
| `check_conversion_permissions(form)` | Returns the reasons for any missing permission (convert the lead, create or link the account, contact and opportunity); used when `get_missing_convert_targets()` is empty. |
| `process_account(form, company)` | Returns the Account: a new one or the chosen one. |
| `process_contact(form, account, company)` | Returns the Contact, linked to the account. |
| `process_opportunity(form, account, contact, company)` | Returns the Opportunity. |

`form_valid()` runs `process_account`, `process_contact` and `process_opportunity` in one transaction, then sets the lead's `won` stage, `converted_contact`, `converted_opportunity` and `converted_at`. See the caveat in [inherit.md](../../horilla/extension/mixin/inherit.md).

`Lead.get_display_name()` returns `"<title>-<id>"` and is what `__str__` uses (pickers, links, notifications). It is a plain method so an extension can change the display text without touching `__str__`.

---

Docs: [kanban.md](../../horilla/contrib/generics/views/kanban.md), [details.md](../../horilla/contrib/generics/views/details.md).

---

## Dashboard funnel (`horilla/contrib/dashboard/funnel.py`)

The **Leads by Stage** and **Deals by Stage** charts use `stage_reach_counts(queryset, stage_field, value_field=None, include_lost=False)`. It counts every record that **reached** a stage, not only those sitting in it now:

- A record counts toward an open stage when its current stage, or any stage it was moved to in the audit log (`auditlog` `LogEntry` updates), is at that stage's order or later.
- A `won` record counts for every open stage and for the won stage; the won and lost stages count only records currently in them.
- Lost records are left out of the funnel (`include_lost=False`): lost stages are not shown, but a lost record still counts for the open stages it reached (at least the first one).
- Stages with the same name across companies are merged. Chart links filter on the first stage id of each bucket.

Since `f314ab076` the function lives in `horilla/contrib/dashboard/funnel.py` (it used to be `horilla_crm/funnel.py`, which no longer exists) so the dashboard module owns it. It has three users:

- the home **Leads by Stage** and **Deals by Stage** charts (`leads/dashboard.py`, `opportunities/dashboard.py` import it from the dashboard module);
- a custom dashboard component with a **Funnel** chart on a stage field (`dashboard/views/chart.py`), which also sums a field when the Y-axis asks for it (`value_field`);
- the **Funnel** chart type of a report: `horilla/contrib/dashboard/registration.py` calls `register_default_report_funnel(stage_reach_counts)`, which applies to every stage field (a relation to a model that has `stage_type` and `order`), so reports on `Lead.lead_status` and `Opportunity.stage` get it without a registration in the CRM apps ([crm_report_types.md](../crm_report_types.md#funnel-charts)). The default report **Leads by Status** is a funnel on `lead_status`.

The stage funnel's chart links and card scopes are described in [dashboard_registration.md](../dashboard_registration.md).

---

## Changes in v1.20.0 (week of 2026-12-07)

Everything below touched the leads app this week; items already described in the body are linked.

| Change | Where it is documented |
|--------|------------------------|
| Lead kanban and card: title plus icon rows, `show_subtitle = False`, `Lead.FIELD_ICONS` (19 icons), user-selectable card fields | [Lead cards](#lead-cards-icons-title-and-three-rows-v1200), [kanban_card_fields.md](../kanban_card_fields.md) |
| Funnel moved to `horilla/contrib/dashboard/funnel.py`; reports use it as the default stage funnel; New Leads (7 Days) card shared with My and counted by local date | [Dashboard funnel](#dashboard-funnel-horillacontribdashboardfunnelpy), [dashboard_registration.md](../dashboard_registration.md) |
| Lead report type related field `lead_status -> stage_type`; default Lead Folder reports (Leads by Source, Leads by Status funnel, My Open Leads, Converted Leads by Source) | [crm_report_types.md](../crm_report_types.md) |
| **Not Equals** operator on number, date, choice, foreign key conditions | [below](#not-equals-and-lead-conditions) |
| `Lead.IMPORT_MATCH_FIELDS` | [below](#import-match-fields) |
| `ConvertedLeadSelect2View` is AJAX only | [below](#converted-lead-picker-is-ajax-only) |
| Default WhatsApp bot rule "Create Lead From New WhatsApp Number" | [below](#default-whatsapp-bot-rule) |
| Merge of public PR 123: lead tests, `support.py`, assignment-rule docs | [tests.md](../tests.md), [assignment_rule.md](assignment_rule.md) |
| Tests moved of the other CRM apps; leads tests were already in a package | [tests.md](../tests.md) |

### Not Equals and lead conditions

The shared condition operator lists gained `("ne", "Not Equals")` for number, float, decimal, date, datetime, boolean, choice, foreign key and other fields (`95a1c786d`, `horilla/contrib/generics/filters.py`). For leads:

- **List filters** on Lead Status, Lead Source (a choice) or Owner (a foreign key) with Not Equals exclude **every** selected value: the comma separated value is split and applied as `~Q(field__in=[...])`. With no value selected the filter does nothing. A date-time field given a date only excludes that whole day.
- **Assignment rule conditions** are evaluated by `compare()` in `leads/assignment/evaluation.py`, which already supported `ne` as inequality of the normalised strings (`actual != expected`). It does not split a comma separated list, so for a multi-value choice only the whole text is compared. Whether the assignment condition form offers every new Not Equals entry was not checked.
- **Scoring rules** map `ne` to `not_equals` (`normalize_scoring_operator`), unchanged.
- Stage conditions are the typical use: "Lead Status is not Lost" is now a single Not Equals filter on the Lead Status foreign key.

### Import match fields

`Lead.IMPORT_MATCH_FIELDS = ("email")` (and the same for `Contact` with `("email")` and `Account` with `("name")`) was added in `b783b1e8e` to tell the data import which fields a record can be matched by when a foreign key column of another import points at a lead, contact or account (**Match by**: Name, ID, then these fields). Note that `("email")` is a plain string, not a one-element tuple (`("email",)`). `match_by_options()` in `horilla/contrib/core/views/import_data/fk_matching.py` loops `for name in getattr(related_model, "IMPORT_MATCH_FIELDS", ())`, so a plain string is iterated one character at a time and none of those characters is a field. As written, the extra Match by choices for these three models are probably never offered. This was read from the code, not run.

### Converted lead picker is AJAX only

`ConvertedLeadSelect2View` (`leads/views/lead_link_from_record.py`, URL name `converted_lead_select2`) returns the converted leads matching `q` for the Select2 box of the Link Records action. Since `9e3badd1c` it answers `render(request, "405.html")` unless the request carries `X-Requested-With: XMLHttpRequest` (jQuery sends it; opening the URL in the address bar does not). `LoginRequiredMixin` already applied.

### Default WhatsApp bot rule

`LeadsConfig.bot_rule_files = ["load_bot_rule/bot_rule.json"]` (`leads/apps.py`, `ca8933114`). The WhatsApp app's **Load Bot Rule** action (Bot Rules page) reads the files an app lists there and creates the chosen rules with their nodes and edges. Leads ships one rule, **Create Lead From New WhatsApp Number** (trigger `inbound_message`, no keywords, no cooldown, active):

| Order | Node (`node_key`, type) | What it does |
|------:|-------------------------|--------------|
| 1 | `find-lead`, `search_record` (start) | Looks for a `leads.lead` whose `contact_number` is `{{conversation.contact_number}}` |
| 2 | `find-contact`, `search_record` | Same on `contacts.contact` |
| 3 | `find-account`, `search_record` | Same on `accounts.account` |
| 4 | `create-lead`, `create_record` | Creates a lead: `title` = "WhatsApp Lead <number>", `last_name` = the conversation's contact name, `contact_number`, `lead_source` = `social_media` |
| 5 | `welcome`, `message` | "Welcome! Thanks for contacting us. Our team will get back to you shortly." |
| 6 | `finish`, `end` | |

Each search links the found record to the conversation (`link_session_record`). Edges: a **found** result on any of the three searches goes straight to `finish` (nothing is created and no message is sent); **not found** moves on to the next search (lead, then contact, then account), and only a miss on all three reaches `create-lead`, then `welcome`, then `finish`. The WhatsApp engine's phone searches ignore more separators and compare the **last 10 digits**, so a number matches with or without the country code.

---

## Upgrading (custom migrations)

The `stage_type` change needs hand-written migrations. Lead stages: `horilla_crm/leads/migrations/0012_lead_stage_type_replaces_is_final.py`. Opportunity stages: `horilla_crm/opportunities/migrations/0008_opportunity_stage_type_replaces_is_final.py` (see [opportunity stages](../opportunities/opportunity_stages.md#upgrading-custom-migrations)). Migration files are not tracked in this repo (`**/migrations/**` is in `.gitignore`); they are part of the public repo's migration set: <https://github.com/horilla/horilla-crm>.

**Why not `makemigrations`.** The generated migration would only add `stage_type` (default `open`), create `LostReason` and drop `is_final`. That loses which stage was the Converted stage, the 0% Lost stages, the stage order, and the stored references to `is_final` (field permissions, export schedules, import history, recycle bin snapshots).

**What `0012` does, in order:**

| Step | Operation |
|------|-----------|
| 1 | `CreateModel` `LostReason`, add `Lead.lost_reason`, add the `unique_lost_reason_per_company` constraint, add `LeadStatus.stage_type` (default `open`) |
| 2 | `classify_and_reorder`: per company, the last stage with `is_final` becomes `won`; a surplus final stage becomes `open`; a non-final stage with 0% probability becomes `lost`; the rest are `open`. Then order is rebuilt: open, `won`, `lost` (parked on high values first, then placed, so the unique order never clashes) |
| 3 | `forwards` (best-effort; a failing step is logged as a warning and does not stop the migration): field permissions on `is_final` move to `stage_type` (dropped when `stage_type` already has a rule for that user or role); export schedules select `stage_type` where they selected `is_final`; import history drops `is_final` from match fields and mappings; recycle bin snapshots of deleted stages get a `stage_type` (final to `won`, 0% to `lost`, else `open`) and lose `is_final` |
| 4 | `seed_lost_reasons`: the default lost reasons for every company |
| 5 | `RemoveField` `LeadStatus.is_final` |

- `atomic = False`: the data updates and the column drop run in separate transactions. PostgreSQL refuses to `ALTER` a table that has pending trigger events from updates in the same transaction.
- Dependencies: `leads` 0011 and `core` 0015 (`ExportSchedule`, `ImportHistory`, `FieldPermission` and `RecycleBin` lived in core at that point; `ExportSchedule` has since moved to the mail app, `core.0018`).
- The reverse is `RunPython.noop`: rolling back re-adds nothing for the data, so `is_final` values are **not** restored.
- Differences from the opportunity migration: leads also create `LostReason` and seed reasons; a surplus final lead stage becomes `open`; the lead migration adds `stage_type` itself (opportunities already had it).

**On an existing database:**

```bash
python manage.py migrate
```

If the schema was already changed by hand or by an earlier generated migration (so the columns already match), mark only these two as applied instead of running them:

```bash
python manage.py migrate leads 0012 --fake
python manage.py migrate opportunities 0008 --fake
```

Faking skips the data steps above, so classify and reorder those stages yourself. A **brand new database** needs nothing special: it is created at the new schema and the default stages already carry `stage_type`.

---

## Related documentation

- [Opportunity stages](../opportunities/opportunity_stages.md)
- [Assignment rules](assignment_rule.md)
- [Initialize Database](../../horilla/contrib/core/initialize_database.md)
- [Kanban generics](../../horilla/contrib/generics/views/kanban.md)
- [Detail generics](../../horilla/contrib/generics/views/details.md)
