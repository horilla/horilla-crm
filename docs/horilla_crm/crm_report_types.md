# Report types and default reports of the CRM apps (`registration.py`, `report_data/reports.json`)

The reports app ([reports.md](../horilla/contrib/reports/reports.md)) does not depend on any CRM app. The CRM apps tell it what they offer through generic hooks in their `registration.py`, and ship their default reports as JSON next to the app. This page lists those registrations and the default reports as of v1.20.0 (commit `01585e4c0`, merged by `06c17f599`).

Hooks used (all in `horilla/contrib/reports/` unless noted):

| Hook | Module | Purpose |
|------|--------|---------|
| `register_model_for_feature(app_label, model_name, features=["report_choices"])` | `horilla.registry.feature` | Offer the model as a **report type** (a module choice when creating a report). |
| `register_report_related_fields(app_label, model_name, {relation: [fields]})` | `reports/utils.py` | Which fields of a related model can be picked behind a relation, for example `contact -> first_name, last_name, email`. Called with the lower-cased model name. |
| `register_virtual_field(app_label, model_name, field_name, verbose_name, annotation)` | `reports/utils.py` | A computed field (annotation) offered as a report column (existing hook). |
| `class XHistory(HistoricalTrendModel, HistoricalSnapshot)` with `tracked_model`, `tracked_fields` and `Meta.proxy = True` | `reports/models.py` (declared in the app's `models.py`) | Remember values of a model over time; the proxy also becomes a **"<Model> (Historical)"** report type. No register call: the class adds itself. |
| `register_report_funnel(app_label, model_name, field_name, builder)` / `register_default_report_funnel(builder)` | `reports/utils.py` | Custom funnel for a field, or the default for every stage field. |

---

## Report types registered by the CRM apps (final code)

| App | Model | `report_choices` | Related fields (`register_report_related_fields`) |
|-----|-------|:----------------:|---------------------------------------------------|
| leads | `Lead` | (existing) | `lead_status` -> `stage_type` (the Lost Leads reports filter on the stage type) |
| opportunities | `Opportunity` | (existing) | `stage` -> `stage_type` (Win/Loss Analysis filters on it) |
| opportunities | `OpportunityContactRole` | yes | `opportunity` -> `name`, `amount`, `close_date`, `expected_revenue`, `probability`; `contact` -> `first_name`, `last_name`, `email` |
| opportunities | `OpportunityTeam`, `OpportunitySplit` | yes | none |
| campaigns | `CampaignMember` | yes | `campaign` -> `campaign_name`, `status`, `campaign_type`, `start_date`; `lead` -> `first_name`, `last_name`, `lead_company`, `lead_source`, `is_convert`; `contact` -> `first_name`, `last_name`, `email`, `contact_source` |
| contacts | `ContactAccountRelationship` | yes | `contact` -> `first_name`, `last_name`, `email`; `account` -> `name`, `industry`, `annual_revenue`, `account_type` |
| forecast | `Forecast` | yes | none |

`OpportunityContactRole`, `CampaignMember`, `ContactAccountRelationship` and `Forecast` are the **new** report types of this release: a "joined" report lists one row per link (a contact on a deal, a lead or contact in a campaign, a contact at an account) with the fields of both sides alongside. `OpportunityTeam` / `OpportunitySplit` are registered in the same file; the diff of `01585e4c0` shows the contact role and campaign member registrations as added, the team and split ones are not in that diff.

Virtual fields (unchanged): `Campaign.roi_percentage` ("ROI %"), `Opportunity.days_open`, `Opportunity.close_month`, `Opportunity.days_to_close`.

### Funnel charts

A report's **Funnel** chart on a stage field counts the records that **reached** each stage. The CRM apps do not register a funnel in the final code: `horilla/contrib/dashboard/registration.py` calls `register_default_report_funnel(stage_reach_counts)`, and `get_report_funnel(model, field)` uses it for any field that points to a model with both `stage_type` and `order` (a stage). That covers `Lead.lead_status` and `Opportunity.stage`. `01585e4c0` first registered the funnel per app (`register_report_funnel("leads", "lead", "lead_status", stage_reach_counts)` and the same for `opportunities`); the merge `06c17f599` removed those calls and the default replaced them. The counting is the same function as the dashboard funnel ([lead_stages.md](leads/lead_stages.md#dashboard-funnel-horillacontribdashboardfunnelpy)); `horilla_crm/funnel.py` no longer exists.

### Historical trend reports

| App | Model | Tracked fields |
|-----|-------|----------------|
| opportunities | `Opportunity` | `amount`, `expected_revenue`, `probability`, `stage`, `stage__stage_type`, `close_date`, `owner`, `forecast_category`, `account` |
| forecast | `Forecast` | `target_amount`, `pipeline_amount`, `best_case_amount`, `commit_amount`, `closed_amount`, `owner`, `status`, `period` |

How it works (`HistoricalSnapshot` and `HistoricalTrendModel` in `horilla/contrib/reports/models.py`; the old `historical.py` and `register_historical_trend` were removed):

- A daily Celery job (and `python manage.py take_historical_snapshots`) stores **one row per record per month** in `HistoricalSnapshot`. Rows older than 24 months (`HistoricalSnapshot.DEFAULT_RETENTION_MONTHS`) are thinned to one per month.
- A foreign key is stored as its id plus its display name at the time (key suffix `_label`), so a renamed stage keeps the name it had then. A related value such as `stage__stage_type` is tracked under the key `stage_stage_type` (`HistoricalTrendModel.history_key()`), because a report field name cannot hold a double underscore.
- Each app declares its own proxy report model in its `models.py`: `opportunities.OpportunityHistory` and `forecast.ForecastHistory`. Their columns read the stored values, and their migrations are in the owning app (`opportunities/0004`, `forecast/0002`). A "Historical" report type needs its content type; `take_snapshots()` creates it on demand.
- If a tracked model is not installed, a warning is logged and the proxy is skipped.

---

## Default reports shipped by the CRM apps

Each app lists `report_files = ["report_data/reports.json"]` on its `AppLauncher`; `contacts` and `forecast` got that attribute in `01585e4c0`. The **Select Default Reports** dialog (`views/default_reports.py`) groups the reports by folder with counts, offers a search box and **Select All**, and hides reports that were already added. A missing content type for an installed model is created instead of the report being skipped. The files carry `chart_type`, `chart_value_field` (several measures separated by commas) and `chart_limit` (Top N).

| Folder | Report | Report type | Chart | Notes |
|--------|--------|-------------|-------|-------|
| Lead Folder | Leads by Source | `leads.lead` | pie | |
| | Leads by Status | `leads.lead` | funnel | stage reach counts |
| | My Open Leads | `leads.lead` | bar | |
| | Converted Leads by Source | `leads.lead` | bar | |
| Opportunity Folder | Opportunity Pipeline | `opportunities.opportunity` | funnel | |
| | My Open Opportunities | `opportunities.opportunity` | bar | |
| | Open Pipeline by Owner | `opportunities.opportunity` | bar | |
| | Closing Next 30 Days | `opportunities.opportunity` | column | |
| | Closed Won Revenue by Month | `opportunities.opportunity` | line | |
| | Win/Loss Analysis | `opportunities.opportunity` | donut | filters on `stage__stage_type` |
| | Opportunities by Lead Source | `opportunities.opportunity` | pie | |
| | Pipeline Trend | `opportunities.opportunityhistory` | line | historical |
| | Pipeline by Stage Over Time | `opportunities.opportunityhistory` | line | historical |
| Account Folder | Accounts by Industry | `accounts.account` | bar | |
| | Top 10 Accounts by Revenue | `accounts.account` | bar | `chart_limit` 10 |
| Campaign Folder | Campaign ROI | `campaigns.campaign` | bar | |
| | Campaign Lead Conversion | `campaigns.campaign` | column | `chart_limit` 10 |
| | Campaigns by Status | `campaigns.campaign` | pie | |
| Contact Folder | Contacts by Source | `contacts.contact` | pie | |
| Forecast Folder | Forecast vs Target by Owner | `forecast.forecast` | column | three measures (`sum__target_amount`, `sum__commit_amount`, `sum__closed_amount`), `chart_limit` 10 |
| | Forecast vs Target Trend | `forecast.forecasthistory` | line | historical |

That is **21** CRM reports (counted from the JSON files). The commit message counts the whole default set, activity reports included, as cut **from 50 to 33**; the rest are outside the CRM apps. Every folder sits under the root folder `Default Reports`.

`horilla_crm/load_data/report.json` is the **demo** reports file: per demo company it loads Leads by Source, Opportunity Pipeline, Closed Won Revenue by Month, Accounts by Industry and Campaign ROI, with the current settings (`01585e4c0` updated it to match).

Filters from the reports app that these reports can use: the **Is Me** operator (the field equals the logged-in user), and date operators (this and last week, month, quarter and year, next 30 days and similar). Which of the default reports actually use them was not checked in the JSON.

---

## Demo data that gives the reports rows

See [demo_data.md](demo_data.md): campaign members, opportunity contact roles and splits, twelve months of generated opportunity history, and contact-account links.

## Related documentation

- [Reports app](../horilla/contrib/reports/reports.md)
- [CRM dashboard registrations](dashboard_registration.md)
- [Forecast type tab](forecast/forecast_type_tab.md)
