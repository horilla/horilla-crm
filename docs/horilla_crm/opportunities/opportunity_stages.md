# Opportunity stages (`OpportunityStage`)

Pipeline stages for opportunities. Configured under **Settings → Opportunities → Stages** and during **Initialize Database** step 6.

Each stage has a **`stage_type`**: `open`, `won` (Closed Won) or `lost` (Closed Lost). The old stored `is_final` field is gone; `is_final` remains only as a read-only property. Existing databases need the custom migration described in [Upgrading](#upgrading-custom-migrations).

---

## Stage types (`OpportunityStage.stage_type`)

- `is_final` is a property: `True` when `stage_type == "won"`. Its setter maps `True` to `won` and `False` to `open` (only when it was `won`). Filter on `stage_type`, not `is_final`.
- Each company keeps exactly **one** `won` stage. Saving a stage as `won` turns the previous one into `open`; deleting the `won` stage makes the last remaining stage `won`.
- Order is always open stages, then Closed Won, then Closed Lost (`_reorder_all_statuses()`; `UpdateOpportunityStageOrderView` only moves open stages). `get_next_order_for_company()` returns the next order after the open stages. `_take_free_order()` parks a stage whose `(company, order)` is already taken on a free high value before the reorder.
- `UpdateOpportunityStageOrderView.post` (and `UpdateLeadStageOrderView`) return a 400 "Invalid IDs" when an `ids[]` value is not plain ASCII digits of at most 18 characters; the final `except` logs the error and returns a fixed "Could not update the stage order" message instead of the exception text.
- The stage list keeps an **Is Final Stage** column (`is_final_col`, computed from the type; `list_column_visibility = False`), next to Order, Name, Probability and Stage Type.
- The stage form (`OpportunityStageForm`, field order name, probability, order, stage type) hides **Order** for Closed Won and Closed Lost, also when it opens on such a stage; Order is not required. `OpportynityToggleOrderFieldView` returns the partial (`show_order_field` is false for `won` and `lost`).
- The create/edit form needs the add or change permission (either opens it). Permission names on the list use `.` (`opportunities.add_opportunitystage`, `change_`, `delete_`).

---

## Default stages constant

**`DEFAULT_OPPORTUNITY_INIT_STAGES`** lives in `horilla_crm/opportunities/models.py`.

Each entry: `name`, `order`, `probability`, `stage_type`. Standard sales pipeline from **Prospecting** through **Closed Won** (order 9, `won`) and **Closed Lost** (order 10, `lost`) (10 stages); the other eight are `open`.

### Where the constant is used

| Consumer | Purpose |
|----------|---------|
| `LoadOpportunityStagesView` | Init modal defaults and company signature grouping |
| `ensure_default_opportunity_stages_on_go_home` | Seed stages on [Go To Home](../../horilla/contrib/core/initialize_database.md) |
| Stage creation views | Reference the same probabilities and stage types |

Import:

```python
from horilla_crm.opportunities.models import (
    DEFAULT_OPPORTUNITY_INIT_STAGES,
    OpportunityStage,
)
```

When creating rows from the constant, copy the entry's **`stage_type`** (the Go Home receiver does). The Initialize Database wizard (`opportunity_stages/custom.py`) still has a per-row "is final" tick and derives the type from the row: `won` when the probability is 100 or the row is ticked, `lost` at probability 0, else `open`.

---

## Initialize Database flow

1. **`lead_stage_created`** with `initialization=True` renders the opportunity stages init screen.
2. User configures stages via `LoadOpportunityStagesView` / `CreateOppStageGroupView`.
3. On completion, navigation continues to home (or full wizard finish).

### Go To Home shortcut

**`initialize_database_go_home`** → `ensure_default_opportunity_stages_on_go_home` creates all default stages when the company has none. Skips if any `OpportunityStage` already exists.

---

## Settings UI

| View | Role |
|------|------|
| `OpportunityStageView` (in `opportunity_stages/base.py`) | [Settings list shell](../../horilla/contrib/core/settings_list_shell.md) |
| Navbar / list / form views | CRUD and ordering |

---

## Signals

| Signal | Module | Role |
|--------|--------|------|
| `opp_stage_created` | `horilla_crm/opportunities/signals.py` | Post-creation actions |
| `lead_stage_created` | `horilla_crm/leads/signals.py` | Chains from lead init to opportunity init |
| `initialize_database_go_home` | `horilla.contrib.core.signals` | Listener: `ensure_default_opportunity_stages_on_go_home` |

---

## Detail pipeline

`OpportunityDetailView` overrides `get_pipeline_choices()` to collapse Closed Won / Closed Lost into a single **Closed** pill (modal via `final_stage_action`).

| Layer | Behavior |
|-------|----------|
| `HorillaDetailView` | Dict pills + **`related_obj`** only; no CRM `is_final` handling. |
| `OpportunityDetailView` | Uses `_pipeline_choice(..., is_final=...)`. The **Closed** pill (and a current Closed Won / Closed Lost pill) is built with `is_final=True`, so it opens the closed-stage modal; this is set in the view because Closed Lost has no `is_final` on the model (the property is true only for `won`). Open stages copy `related_obj.is_final`, which is `False`. |

Same generic/`related_obj` split as leads — see [lead stages](../leads/lead_stages.md#kanban--detail-pipeline) and [details.md](../../horilla/contrib/generics/views/details.md). Unlike leads, the closed-stage modal changes only the stage; there is no lost reason list for opportunities.

`OpportunityKanbanView` and `OpportunityGroupByView` set `group_expand_fields = ("stage",)`, so every stage is listed even with no records. The **Deals by Stage** chart counts every deal that reached a stage, from the audit log (`stage_reach_counts` in `horilla/contrib/dashboard/funnel.py`), shows the open stages and Closed Won, and leaves Closed Lost out; see [lead stages](../leads/lead_stages.md#dashboard-funnel-horillacontribdashboardfunnelpy) for the counting rules. Dashboard links: the **Open Deals** and **Won Deals** cards open the list filtered by the open or won stage ids, and on My Dashboard also by the viewer's own deals.

### Opportunity cards (v1.20.0)

`OpportunityKanbanView` (grouped by `stage`) and `OpportunityCardView` (`opportunity-card`) set `show_subtitle = False`, so a card is a bold title and icon rows from `Opportunity.FIELD_ICONS`:

| View | `columns` | Rows |
|------|-----------|------|
| `OpportunityKanbanView` | `name`, `account`, `amount`, `close_date` | account, amount, close date (before: `name`, `amount`, `owner`, `close_date`, `expected_revenue`) |
| `OpportunityCardView` | `name`, `owner`, `close_date`, `expected_revenue`, `stage` | owner, close date, expected revenue, stage |

The stage icon is `fa-flag`; the full icon table, the `FIELD_ICONS` API and the user-selectable **Kanban Card Fields** are in [kanban_card_fields.md](../kanban_card_fields.md).

The closed-stage popup preselects **Closed Won**, unless the opportunity is already Closed Lost. The stage radios are not `required`; submitting with none selected shows "Please select Closed Won or Closed Lost." and does not send the request. The reply script is appended to `document.body`, so closing the modal does not interrupt the HTMX swap.

The **Won** and **Lost** pills in the popup (`opportunities/select_closed_stage.html`) are drawn with the shared status badge (`{% status_badge _("Won") variant="success" %}`, `variant="danger"` for Lost) instead of hand-written markup (`a6241a5ec`), so they use the shared padding and shades and differ slightly in size and tone from before.

`email` is on both opportunity forms, after Amount.

Edit Details and the opportunity forms keep **Probability** read-only. Changing **Stage** refreshes Probability from that stage, and Expected Revenue from Amount × Probability. Saving with an empty Amount clears Expected Revenue.

---

## Changes in v1.20.0 (week of 2026-12-07)

| Change | Details |
|--------|---------|
| Funnel module moved | `stage_reach_counts` lives in `horilla/contrib/dashboard/funnel.py` (was `horilla_crm/funnel.py`); the **Deals by Stage** chart imports it there. It is also the default funnel of report charts on `Opportunity.stage` ([crm_report_types.md](../crm_report_types.md#funnel-charts)) |
| Home dashboard | Open Deals and Won Deals cards and the Deals Closing table are shared with My Dashboard; new **My Win / Loss** donut (My only); each stage link uses `stage_ids(model, "open" \| "won" \| "lost")` ([dashboard_registration.md](../dashboard_registration.md)) |
| Cards | Kanban and card views: title, three icon rows, `show_subtitle = False` ([above](#opportunity-cards-v1200)) |
| Stage conditions | "Not Equals" works on the **Stage** foreign key in filters: "Stage is not Closed Won" excludes every stage picked; see [forecast_type_tab.md](../forecast/forecast_type_tab.md#not-equals-in-lead-opportunity-and-forecast-conditions) for how forecast type conditions treat `ne` |
| Reports | Opportunity related field `stage -> stage_type`; new report types `OpportunityContactRole`, `OpportunityTeam`, `OpportunitySplit`; `Opportunity` tracked for historical trend reports; 9 default reports ([crm_report_types.md](../crm_report_types.md)) |
| Demo data | Contact roles (600), splits (218) and generated 12-month history ([demo_data.md](../demo_data.md)) |
| Team permission wording | The docstring of `OpportunityTeamFormView.has_permission` no longer names another CRM; behaviour is unchanged: any authenticated user may create their own Opportunity Team and edit a team they own |
| Tests | `horilla_crm/opportunities/tests/` ([tests.md](../tests.md)) |

---

## Upgrading (custom migrations)

Replacing `is_final` with `stage_type` needs a hand-written migration: `horilla_crm/opportunities/migrations/0008_opportunity_stage_type_replaces_is_final.py`. Lead stages have the matching `horilla_crm/leads/migrations/0012_lead_stage_type_replaces_is_final.py` (see [lead stages](../leads/lead_stages.md#upgrading-custom-migrations), which has the full explanation and the lead-specific steps). Migration files are not tracked in this repo (`**/migrations/**` is in `.gitignore`); they are part of the public repo's migration set: <https://github.com/horilla/horilla-crm>.

**Why not `makemigrations`.** `stage_type` already existed here, so the generated migration would only drop `is_final`. That loses which stage was Closed Won, the 0% Closed Lost stages, the stage order, and the stored references to `is_final` (field permissions, export schedules, import history, recycle bin snapshots).

**What `0008` does, in order:**

| Step | Operation |
|------|-----------|
| 1 | `classify_and_reorder`: per company, the last stage that is final and not typed `lost` becomes `won` (or, with none, the last stage typed `won`). Any other stage that was only typed `won` becomes `open`, so each company keeps exactly one Closed Won. A non-won stage with 0% probability becomes `lost`; an explicitly `lost` final stage stays `lost`; other stages keep their type. Order is rebuilt: open, `won`, `lost` (parked on high values first, then placed) |
| 2 | `clean_references` (best-effort; a failing step is logged as a warning): field permissions on `is_final` move to `stage_type` (dropped when `stage_type` already has a rule); export schedules select `stage_type` instead of `is_final`; import history drops `is_final`; recycle bin snapshots get a `stage_type` (explicit `lost` stays `lost`, final becomes `won`, 0% becomes `lost`, a stored `won` that was not final becomes `open`) and lose `is_final` |
| 3 | `RemoveField` `OpportunityStage.is_final` |

- `atomic = False`: the data updates and the column drop run in separate transactions (PostgreSQL refuses to `ALTER` a table with pending trigger events from updates in the same transaction).
- Dependencies: `opportunities` 0007 (`0007_team_selling_access`) and `core` 0015.
- The reverse is `RunPython.noop`: rolling back does not restore `is_final` values.
- Unlike the lead migration, this one creates nothing and seeds no lost reasons.

**On an existing database:** run `python manage.py migrate`. If the schema was already changed by hand or by an earlier generated migration, fake only these two: `python manage.py migrate leads 0012 --fake` and `python manage.py migrate opportunities 0008 --fake` (faking skips the data steps, so classify and reorder those stages yourself). A **brand new database** needs nothing special.

---

## Related documentation

- [Opportunity team](opportunity_team.md)
- [Initialize Database](../../horilla/contrib/core/initialize_database.md)
- [Lead stages](../leads/lead_stages.md)
- [Detail generics](../../horilla/contrib/generics/views/details.md)
