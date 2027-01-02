"""CRM module version information."""

from horilla.utils.translation import gettext_lazy as _

__version__ = "1.11.30"
__module_name__ = "CRM"
__release_date__ = ""
__description__ = _("CRM module for managing leads, contacts, and opportunities.")
__icon__ = "assets/icons/icon2.svg"

__1_11_30__ = _(
    "Won Revenue by Month follows the user's calendar and each "
    "point opens its own deals. Forecast dashboard cards follow the "
    "user's calendar: a Gregorian month period reads as its Shamsi "
    "dates when it is not a Shamsi month, and without a forecast "
    "period the cards cover the quarter of the user's calendar. "
    "Messages after changes to leads, lead conversion, stages, "
    "opportunity teams and splits, big deal alerts, assignment and "
    "scoring rules and record hierarchies follow the user's "
    "language."
)

__1_11_29__ = _(
    "An invalid id or value shows an error instead of a server error in "
    "the account hierarchy, the forecast page, navbar and filters, the "
    "lead close and stage forms, the closed stage dialog, the campaign "
    "and contact hierarchy, the lead detail tabs, the assignment rule "
    "navbar and the stage order updates, which answer 400 without the "
    "exception text. Edit and delete on related rows (contact-account "
    "links, opportunity roles and team members, opportunity split "
    "settings and team access) follow the parent record's permission. "
    "Forecast and chart dates, the forecast period picker and the Won "
    "Revenue by Month labels use the user's calendar. The campaign "
    "related list titles are translated. Access type, lead source and "
    "industry choices come from the shared choices file."
)

__1_11_28__ = _(
    "The forecast table is laid out like a Group By view, opens on the "
    "current quarter, uses the Currency Management format and shows trends "
    "on role rows. Forecast charts follow the Forecast Type of the period's"
    " targets, and Chart Analysis uses the Horilla chart library. Home "
    "components are registered with keys and scopes, with Target Progress, "
    "Target vs Achieved, Cumulative Achievement and Forecast Coverage "
    "charts and a My Win / Loss donut. Funnel, report type and historical "
    "trend registrations are added, with OpportunityHistory and "
    "ForecastHistory proxy models in their own apps. Kanban and card views "
    "show a header, a sub title and chosen fields with field icons, and the"
    " demo contacts are linked to their accounts. Leads react to the "
    "meeting.scheduled event instead of importing the booking app. A "
    "malformed forecast type id no longer causes a server error, and "
    "forecast targets offer only users of the active company."
)

__1_11_27__ = _(
    "Leads and Opportunities: stage_type (open, won, lost) replaces "
    "is_final. Each company keeps one Converted or Closed Won stage, and "
    "stages run open, won, lost. The lead pipeline ends in a Closed pill "
    "that opens a dialog to convert the lead or mark it lost with a reason;"
    " admins manage the reasons under Settings, Lead, Lost Reasons. The "
    "Leads by Stage and Deals by Stage charts count every record that "
    "reached a stage and leave lost records out. The lead Kanban has a "
    "Converted column that asks for the lost reason or the conversion on "
    "drop. A converted lead keeps Related Lists read-only, and every status"
    " and stage is listed in Kanban and group-by. The convert view has "
    "get_missing_convert_targets() and public process steps for extensions,"
    " and a lead's display name comes from get_display_name(). The Email to"
    " Record form is validated, assignment rule conditions need their users"
    " or roles, and the lost reason edit and delete buttons work. Contacts "
    "reject a future birth date and the score cannot be edited. A campaign "
    "member needs a lead or a contact. Opportunity Add Members is required,"
    " checks each row and hides current members. Forecast: Set Target "
    "preselects the period and type, a role's target splits among its "
    "lowest roles, required fields are marked, and targets follow the "
    "forecast target permissions. Links to accounts, contacts, campaigns "
    "and opportunities, opportunity team roles, scoring criteria and the "
    "lead and opportunity settings pages follow the permissions of what "
    "they manage."
)

__1_11_26__ = _(
    "Forecast: Set Target For is one choice, User, Role or Role Hierarchy. "
    "A role target is one total split among the users, and a manager sees "
    "their team's forecast. Leads: the page opens on Kanban; Title is "
    "required and the other fields can be left blank; assignment skips "
    "unavailable users; the converted-lead window shows the new account, "
    "contact and opportunity; conversion does not start an approval. "
    "Opportunities and Campaigns open on Kanban. Product tours cover "
    "Accounts, Contacts, Campaigns, Opportunities and Forecast. Demo data "
    "loads 20 campaigns and links leads, accounts, contacts and opportunities."
)

__1_11_25__ = _(
    "Leads: product tours for the list and a single lead. Opportunities: "
    "Probability and Expected Revenue refresh live in Edit Details, and "
    "Expected Revenue clears when Amount is empty. Contact bulk update "
    "links country and state. Team Selling uses the shared status badge. "
    "Demo fixtures live in a shared folder, and the sample data is larger."
)

__1_11_24__ = _(
    "Leads: Round Robin assignment; Allow Owner Reassignment locks the owner "
    "of a rule-assigned lead; conversion checks permission and Select "
    "Existing stays in scope; Get started adds Lead Stages and Import Leads. "
    "Opportunities: Team Selling Setup asks for an active company; a message "
    "can go to the primary contact; Get started adds Opportunity Stages. "
    "Delete follows the shared delete and delete-own rules. CRM records are "
    "included in global search, and list search covers their fields."
)

__1_11_23__ = _(
    "Leads: only one assignment rule stays active per company; default "
    "cadence conditions use lead status ids; converting a lead needs the "
    "convert or convert-own permission; the web-to-lead builder lists "
    "fields when the company has no saved form. Opportunities: the email "
    "field is on the forms; Team Selling and Opportunity Split settings "
    "say who can use them; the closed-stage popup defaults to Closed Won; "
    "own splits follow the shared owner rule. Scoring conditions can use "
    "a user's department, role and company."
)

__1_11_22__ = _(
    "Register accounts, campaigns, contacts, leads and opportunities for "
    "cadences. Limit chart axes to meaningful fields, with scores, "
    "percentages and employee counts using Average, Minimum and Maximum. "
    "Add spam protection on the public web-to-lead form. Scoring rules "
    "match condition operators and logical joins, and show readable values. "
    "Rename Role to Customer Role on contact and opportunity relations. "
    "Show the parent in the breadcrumb when a record is opened from View "
    "Hierarchy. Default duplicate rules use separate create and edit "
    "messages. Stage modals use the shared header and theme styling."
)

__1_11_21__ = _(
    "Show leads, contacts, accounts and opportunities in the optional phone "
    "mode: each app opts its model in and says in its mobile.py which "
    "fields make the row, the status and the Call and Email buttons. "
    "Require change access on the parent record for account, contact and "
    "campaign related forms, and on the opportunity for splits, team and "
    "contact roles. Scoring rules require view permission, and adding a "
    "criterion to a deleted rule shows an error. Link Leads/Records uses a "
    "link icon and list rows show five actions."
)

__1_11_20__ = _(
    "Leads: apply assignment rules on create, including email-to-lead name "
    "and requirements from the mail; company-scope Assign To on rule "
    "conditions. Converted leads record the contact, opportunity and time, "
    "stay read-only, and can be linked so their activities, notes and emails "
    "show on the contact, account and opportunity. Readable labels on "
    "conversion history fields."
)

__1_11_19__ = _(
    "Email-to-Record creates Contacts via Inbox (not only Leads); Opportunity "
    "pre-save amount for edge-trigger automations; company-scope opportunity "
    "team/owner pickers; move CRM-dependent demo fixtures into leads/contacts/"
    "opportunities; opt into activity_related and custom calendar registries."
)

__1_11_18__ = _(
    "Let opportunity owners manage their own team without extra admin "
    "permissions; default record edit actions to single-step; fix forecast "
    "empty states, navbar, and broken Go To Forecast Type links; add "
    "#mainContent on forecast permission-denied."
)

__1_11_17__ = _(
    "Leads: wrap create/edit form_valid in transaction.atomic so assignment rules "
    "keyed on custom fields match on create; show Delete for full Lead permission; "
    "pass booking meeting_url onto Activity; rename lead_company verbose_name; show "
    "lead_owner on detail; move tests into leads/tests/. Scoring: collapse "
    "compute_score() to O(1) queries per save. Forms: form_mode for multi/single-step "
    "switching; full-permission users can pick any Lead Owner. Custom fields: "
    "recognize single_choice in filters."
)

__1_11_16__ = _(
    "Form Layouts: Lead and Opportunity opt in via the feature registry with "
    "CRM-side create-form tests. Forecast: fix fiscal-year N+1 on type tab and "
    "navbar. Opportunities: cache OpportunitySettings per company; related-list "
    "and pipeline detail reuse parent/related_obj without extra gets. Leads: "
    "web-to-lead SITE_URL public links; related-list and kanban/detail pipeline "
    "perf; move CRM-specific form-layout and field-requirements tests out of "
    "platform contrib suites. Menus: sub-sidebar refresh when switching sections."
)

__1_11_15__ = _(
    "Scoring: offload recalculation to Celery; add a partial index on active rules by "
    "module. Stages: company-scope lead/opportunity stage views; prevent crash when "
    "saving a final stage with no order; prevent crash when adding a default opportunity "
    "team with an invalid form. Leads: fix Web to Lead builder crash and missing embed "
    "code; public form hardening. Floating menus: show actions when the user has any "
    "required permission. Prefer Horilla import shims; ScriptResponse for stage reload "
    "scripts; gate assignment-rule email on outgoing mail config; API tenant hardening."
)

__1_11_14__ = _(
    "Opportunities: grant team members access via opportunity_access; use "
    "my_settings_list_shell for Team Selling; simplify detail field configuration; fix "
    'split modal width and remove-row for new splits; remove invalid ForeignKey default=""; '
    "shared empty_state and is_active toggle partials. Leads: company-scope custom stage "
    "save/create; Field Requirements registration; assignment-rule and stage column labels "
    "from verbose_name. Forecast: full list view on opportunity pagination; speed period "
    "matching by grouping by owner; empty-state gates; DB indexes. Campaigns/Contacts: "
    "ForeignKey default cleanup, indexes, and gettext on remaining strings. Scoring rules: "
    "shared is_active and empty_state markup."
)

__1_11_13__ = _(
    "Initialize Database: centralize DEFAULT_LEAD_INIT_STAGES and "
    "DEFAULT_OPPORTUNITY_INIT_STAGES; seed stages on Go To Home. Leads: show saved "
    "web-to-lead capture form; preserve legacy state values against subdivision codes; "
    "correct demo fixture regions. Opportunities: big-deal alert empty-state illustration. "
    "Forecast: fix period filter and viewport-fit layout. Campaigns: group default ROI "
    "report by type with sums. Scoring rules: remove navbar reload option."
)

__1_11_12__ = _(
    "Opportunities: auto-calculate Probability from the selected Stage; keep Opportunity "
    "Splits consistent with Team Selling. Forecast: avoid N+1 when computing closed-deals "
    "count. Cadence tab decoupled into the cadences extension. Persian i18n plus bulk-update "
    "and breadcrumb fixes on CRM screens."
)

__1_11_11__ = _(
    "Restore list-view table cell borders and sticky column alignment. Drop the "
    "per-page color-picker script from the lead form builder in favor of the shared "
    "accent-color default. Translate child-account and child-contact removal confirms. "
    "Opportunity name fields use example placeholders."
)

__1_11_10__ = _(
    "Forecast: correct trend formatting and period aggregation; fix navbar stacking above "
    "the sidebar. Opportunities: recognize DRF requests when resolving the team-selling "
    "company. Prioritize the Duplicate list action across accounts, contacts, campaigns, "
    "leads, and opportunities. Seed default CRM reports for accounts, campaigns, leads, "
    "and opportunities."
)

__1_11_9__ = _(
    "Accounts and Contacts: rename phone fields to contact_number (and related secondary/"
    "assistant contact_number fields), updating models, forms, API serializers, list/"
    "kanban/card/detail columns, lead conversion, and convert-success modal. Weekday "
    "selection uses the shared checkbox-grid widget instead of Select2 pills."
)

__1_11_8__ = _(
    "Wrap lead and forecast form placeholders with gettext_lazy. Opportunities approval "
    "detail sections now use messages.error with HTMX reload instead of window.alert. "
    "Normalized lead, contact, and account fixture phone numbers to international format."
)

__1_11_7__ = _(
    "Auto-convert leads when is_convert flips true outside the manual conversion view. "
    "Migrated modal and HTMX trigger script returns to ScriptResponse and HxTriggerResponse."
)

__1_11_6__ = _(
    "Registered Account, Contact, and Lead as callable models for Calls Click-to-Call "
    "(account_number, phone, and contact_number fields)."
)

__1_11_5__ = _(
    "Accounts: corrected lead_source choice key from social media to social_media. "
    "Replaced direct owner checks with subordinate-aware get_allowed_user_ids() filtering "
    "across accounts, contacts, leads, and opportunities related lists and campaign actions. "
    "Moved CRM form permission guards from get() to has_permission() with "
    "check_record_change_access and check_record_delete_access on parent records. "
    "Hierarchy modals now traverse to the root ancestor and highlight the active node for "
    "campaigns, accounts, and contacts. Added circular parent-child validation on Contact, "
    "Account, and Campaign. Forecast: fixed cached_property misuse in type-tab views. "
    "Fixed account hierarchy view_own permission check."
)

__1_11_4__ = _(
    "Contacts: initialize account before conditional relation lookup on model save. "
    "Forecast: avoid constant-test checks when reading cached company access in "
    "forecast-type tab views."
)

__1_11_3__ = _(
    "Forecast: excluded currency and current_amount from ForecastTargetForm; fixed "
    "active-tab detection and wrapped opportunity-type labels with i18n; refactored "
    "forecast-type table period-cell layout and sticky-column sizing; reduced N+1 "
    "queries and cached repeated fiscal-year checks. Normalized contact fixture country "
    "values to ISO 3166-1 alpha-2 codes."
)

__1_11_2__ = _(
    "Refactored leads core views into tab sub-packages and opportunities split and stages "
    "views into sub-packages. Standardized first-party import section headers and migrated "
    "transaction imports to horilla.db. Leads: fixed Go to Leads navigation from convert "
    "success modal; enhanced web-to-lead form with Select2 and improved styling. "
    "Opportunities: fixed team selling and split checks via _resolve_company and all_objects "
    "OpportunitySettings lookups; scoped OpportunityTeamForm user choices to active company."
)

__1_11_1__ = _(
    "Lead and opportunity stage saving now validates first and uses update-or-create "
    "instead of delete-and-recreate, so stages still referenced by leads or opportunities "
    "are no longer deleted (preventing ProtectedError on the PROTECT FKs). CSRF protection "
    "restored on stage-group and custom-stage views with csrf_token added to the HTMX "
    "forms. Fixed KeyError on multi-step create forms by removing direct created_by / "
    "updated_by access stripped by HorillaMultiStepForm. Removed redundant fields "
    "attributes superseded by form_class on forecast, assignment-rule, opportunity-team, "
    "and scoring-rule single-form views, plus docstring coverage for pylint compliance."
)

__1_10_0__ = _(
    "Aligned with platform 1.10: imports and integrations target contrib packages "
    "and short Django app labels (core, generics, mail, activity, and other shared modules). "
    "URL namespaces, static paths, permission strings, and ForeignKey string references "
    "updated where they cross into contrib apps; the CRM module keeps its original app label "
    "and database table prefix."
)

__1_4_0__ = _(
    "Enhanced CRM fixtures with additional fields. Improved UI refinements "
    "including navbar z-index fixes, KPI color consistency, and standardized "
    "template formatting across leads, accounts, campaigns, contacts, "
    "and opportunities modules."
)

__1_3_0__ = _(
    "Introduced advanced CRM visualization capabilities including chart views, "
    "timeline (Gantt-style) views, split layout navigation, and card-based record "
    "views. Improved pipeline data exploration and navigation across Leads, "
    "Accounts, Campaigns, Contacts, and Opportunities."
)

__1_2_0__ = _(
    "Enabled advanced quick filters, improved column selector behavior, "
    "refined CRM list view consistency, and enhanced filtering reliability "
    "across Leads, Accounts, Contacts, Campaigns, and Opportunities."
)

__1_1_0__ = _(
    "Migrated CRM sub-apps to Horilla AppLauncher and replaced Django utilities "
    "with horilla.utils.decorators, horilla.utils.translation, and horilla.shortcuts "
    "where applicable."
)
