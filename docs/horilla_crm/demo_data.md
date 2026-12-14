# Demo data added to the CRM apps in v1.20.0

The demo data of an app is declared on its `AppLauncher` (`apps.py`, attribute `demo_data`: one dict or a list of dicts) and loaded in `order`. A block has `files` as `(load step, path)` tuples, an optional `key`, `options` and `default` (the record counts a user can choose), `configurable: False` (no count of its own), and an optional `prepare` dotted path to a function that edits the parsed rows before they load. Rows whose foreign keys point at a record that was not loaded are cleared or dropped by the loader. This page lists what the weekly changes added.

| App | Block `key` | File (load step) | Rows | `order` | `prepare` | Why |
|-----|-------------|------------------|-----:|--------:|-----------|-----|
| contacts | `contact_account_links` | `load_data/contact_account_relationship.json` (18) | 1,715 | 8 | none | Gives the **Account** row of the contact kanban card a name ([kanban_card_fields.md](kanban_card_fields.md)) |
| campaigns | `campaign_members` | `load_data/campaign_member.json` (39) | 500 | 8 | none | Leads and contacts in each campaign; the campaign totals are worked out from these rows |
| opportunities | `opportunity_contact_roles` | `load_data/opportunity_contact_role.json` (37) | 600 | 8 | `horilla_crm.opportunities.demo.prepare_contact_roles` | Contacts on each deal, so the joined reports have rows |
| opportunities | `opportunity_splits` | `load_data/opportunity_split.json` (38) | 218 | 8 | `horilla_crm.opportunities.demo.prepare_splits` | Revenue credit split between reps (salesperson reports) |
| opportunities | `opportunity_history` | `load_data/opportunity_history.json` (41) | 0 (file is empty) | 9 | `horilla_crm.opportunities.demo.generate_opportunity_history` | Twelve months of deal history for the historical trend reports |
| leads | (existing block) | | | | `horilla_crm.leads.demo.prepare_demo_rows` | Fixes converted and lost leads (existing) |

All new blocks are `configurable: False`: they follow the accounts, contacts, leads, campaigns and opportunities that were chosen, and they load after them. `opportunity.json` (the deals themselves) was also edited in `01585e4c0` (504 changed lines).

## Contact to account links

- Matched by the account name in each demo contact's description ("VP of Operations at Curewell Co Medical Centre"), inside the same company.
- 1,715 of the 2,000 demo contacts get a link; the others were converted from leads and name no account.
- Existing databases are not changed; the links exist only when the demo data is loaded.

## Opportunity contact roles and splits (`opportunities/demo.py`)

- `prepare_contact_roles(rows)`: each row names a role (`{"name": ...}`); the function replaces it with the company's `CustomerRole` of that name (`CustomerRole.all_objects.get_or_create(company_id=..., customer_role_name=...)`), cached per `(company, name)`. A missing role is created.
- `prepare_splits(rows)`: each row names a split type by `label`; it is replaced with the company's `OpportunitySplitType` of that name (the Revenue type that splits the amount and totals 100%), created when missing.

## Generated opportunity history (`generate_opportunity_history`)

Real history exists only after the daily snapshot job has run for a while, so the demo rows are **computed from the loaded opportunities** and added as `reports.historicalsnapshot` rows (one per deal per month; the current month and the eleven before it):

- It runs only when `Opportunity` is a tracked historical model and the granularity is monthly (`period_granularity() == "month"`); otherwise it does nothing.
- A deal does not exist before its creation month (`created_at`).
- For months before the current one the **amount** and **expected revenue** drift by a deterministic factor between 0.90 and 1.10, derived from an MD5 of the deal id and the number of months back, so repeated loads give the same history.
- An **open** deal sits in an earlier open stage of its company (`step = (ago * (seed % 3 + 1)) // 2` stages back, not before the first). A **closed** deal is still in an open stage before its close month; from its close month on it keeps its real stage. Each snapshot stores `stage`, `stage_label` and `stage_stage_type`.
- Forecast history is **not** generated: only opportunities are.

## Tests and caveats

- Loading the demo data is covered by the apps' fixture tests (for example the campaign fixture test, which now reads `load_data/campaign.json` one folder up from `tests/`).
- A smaller demo count (for example fewer accounts) leaves some links, members and roles pointing at records that were not loaded; the loader drops them, so counts of linked rows vary with the chosen options.

## Related documentation

- [Report types and default reports](crm_report_types.md)
- [Kanban and card views](kanban_card_fields.md)
