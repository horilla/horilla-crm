# Changelog

All notable changes to Horilla CRM are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

This file starts at **1.13.8**, the first release maintained in this format. Releases
before it are documented on the
[releases page](https://github.com/horilla/horilla-crm/releases) and are not reproduced
here — they predate this convention and back-filling them would misrepresent how they
were recorded at the time.

Each released version corresponds to a git tag of the same name (bare semver, no `v`
prefix) and to the Docker tag `horilla/horilla-crm:<version>`. `horilla/__version__.py`
is the single source of truth for the **whole CRM product** version (not only the
`horilla/` package directory); the release workflow refuses to publish an image whose
tag disagrees with it. See [docs/versioning.md](docs/versioning.md).

Horilla CRM also versions its applications independently — each app carries its own
`__version__.py`, surfaced together by `horilla/utils/version.py`. Those app versions
move on their own cadence and are not tracked in this file.

## [Unreleased]

<!--
Add entries here as you merge, under the headings below. Drop any heading you
do not use. At release time, rename this section to the new version with its
date and open a fresh Unreleased above it.

### Breaking      — requires action from an existing installation before or on upgrade
### Added         — new features
### Changed       — changes to existing behaviour
### Deprecated    — soon-to-be-removed features
### Removed        — features removed in this release
### Fixed         — bug fixes
### Security      — vulnerabilities fixed; link the advisory and credit the reporter
-->

## [1.21.1] — 2027-01-02

Upgrading: run `pip install -r requirements.txt` (asgiref is now pinned to
3.14.0) and `collectstatic`, and add the `/ws/` block of `docker/nginx.conf` to a
copied nginx config.

### Changed

- Phone mode (`/m/`), its sign-in page included, uses the colour theme of the
  Theme Manager, as the desktop does.
- This Week, This Month and This Year in list filters, reports and dashboard
  conditions, the reports' Last and Next operators, Last 6 Months, and the months
  of Won Revenue by Month follow the user's calendar, as the chart periods already
  do. Users of the Gregorian calendar see what they saw before.
- Shamsi dates are written with Latin digits everywhere (`1405-10-02`, `دی 1405`):
  charts, lists, history, the timeline, the calendar and the date picker. They used
  Persian digits beside amounts, axes and inputs in Latin ones.
- A forecast period named after its Gregorian month ("December 2026") reads as its
  Shamsi dates on the dashboards when it is not a Shamsi month. Without a forecast
  period the forecast cards cover the quarter of the user's calendar.
- Chart labels are translated: field names, metrics, periods and the remaining
  tooltip texts, with Persian translations.

### Fixed

- Database connections close after each request instead of staying open unused for
  60 seconds, which could exhaust the database's connections under load and return
  server errors. `DB_CONN_MAX_AGE` still sets another value.
- A client that closes the connection while its request is being served no longer
  freezes the server process for good; asgiref goes from 3.11.0 to 3.14.0.
- List Fields opens again for a list whose model has custom fields; it
  returned a server error and the page stayed dark.
- A dashboard condition Not Equals with several values excludes each of them; it
  excluded nothing.
- A dashboard page opens without first working out all of its KPIs and charts. The
  results were not used, and each card then asked for its own again.
- A stacked chart or heatmap grouped by a user first shows names instead of ids,
  and no longer repeats a series for models with a default ordering.
- Messages after saving, deleting, restoring or changing permissions follow the
  user's language; about a hundred were always in English. Persian translations are
  added for them and for the messages that had none, such as the one after editing
  the profile.
- A component with a date window (Last 6 Months, Next 7 Days...) opens the records
  it counted, and each point of Won Revenue by Month opens its own deals.
- The Chart layout of a list fits the window; on a low one its axis and legend were cut
  off. The card scrolls only when less than 200px is left for the chart.
- Lists and charts fill the page again when the window grows; they kept the height
  they had in the small window.
- Chart tooltips stay inside their card and read correctly right to left.
- Edit Details, on the desktop and on the phone, shows custom fields in the place they
  have on the Details tab and leaves out those removed from it; it listed all of them
  last.
- The mobile login page opens again without a `next` address; it returned a server
  error.
- Rich text keeps only the classes the editor writes, so text pasted from another
  page no longer lies over the notes below it.
- Bulk export, a From mail server, multi-select fields, the company on the Shift
  Hour form and Load Bot Rule show an error for an invalid id instead of a server
  error. Save as Draft no longer falls back to the primary mail server for a
  server that does not exist.
- The Docker nginx config forwards WebSockets, so notifications and WhatsApp
  conversations update live behind it.

### Security

- A very large approver row count posted to an approval rule form can no longer
  hang the server; the count is limited to 100.

## [1.21.0] — 2026-12-21

### Breaking

- Resubmitting a rejected review field as the record owner needs the
  **change own** Review Job permission. Approvers and users with the change
  permission are unaffected. Grant it to roles whose users resubmit only
  because they own the record.
- Review decisions moved out of `ReviewJob.additional_info` into the
  `ReviewDecision` ledger. Run `python manage.py migrate` before using this
  release. Reviews migration `0007_review_decisions_ledger` is hand-written: it
  copies `field_reviews` and `review_history` of every review job into the
  ledger, checks that the number of events and the current decisions of each
  job match, and only then removes those two keys. If a job does not match, the
  migration stops with the job ids and changes nothing. It cannot be reversed,
  so back up the database first.
- Shift hours have their own permissions (`view_shifthour`, `add_shifthour`,
  `change_shifthour`, `delete_shifthour`) instead of borrowing the business
  hour ones. A role that only holds the business hour permissions needs the
  shift hour permissions added to keep managing shift hours.
- Permissions that nothing can use are no longer created, and the ones left
  behind are removed after `migrate`: own permissions of models without an
  owner, and every permission of models marked `@permission_exempt_model`.
  Existing grants on supporting models move to the main model's permission
  (for example report folders follow the Report permissions, dated conversion
  rates follow Multiple Currency, WhatsApp conversations and messages follow
  the WhatsApp account).

### Added

- Review Jobs has a Review Jobs tab and a Review History tab. A review job opens
  in a full page with a Details tab and a Decision Timeline tab, approvers
  decide on a field from the page, and the record owner corrects a rejected
  field and resubmits it for every approver.
- The WhatsApp tab shows on every record of a model that has one. An opportunity
  chats on the phone number of its primary contact.
- A ViewSet can set `permission_model`, `permission_parent_field` and
  `own_records_field` so list scoping and object checks follow the main model's
  permission, a parent record's access or the user's own rows.
- A `month_year` and a `short_date` template filter that follow the user's
  calendar.

### Changed

- A record owner with the **view own** Review Job permission sees the reviews of
  their records in Review Jobs and Review History, each review once and not
  when they are one of its approvers. A review job reports the record owner as
  its owner, so the own permissions apply. Review Jobs gets bulk select.
- Chart periods (weeks, months, quarters and years), chart and forecast date
  labels, report snapshot labels and scheduled export dates follow the user's
  calendar, so a Shamsi user sees Shamsi periods and month names.
- Record screens follow the parent record's permission: the Email tab, mail sent
  from a record, related rows on accounts, contacts and opportunities, bookings
  assigned to the user, and custom calendars owned by the user.
- Supporting models (history and log rows, per-user preferences, integration
  settings, join and child models) no longer show in Roles and Permissions.
- The My Settings Shift Hours page needs `view_shifthour` or
  `view_own_shifthour`.
- The review timeline is read from the ledger and is no longer rebuilt when the
  tab is opened.
- Chart text uses the page font on right-to-left pages so legend items do not
  overlap.
- The report and folder list pages and their row actions share one template
  each.

### Fixed

- Malformed ids and values no longer cause a server error in the account,
  forecast, lead, opportunity, campaign and contact views, the kanban move and
  column order, the multi-step form, the fiscal year form, the redirect
  fallback, the cadence, call provider, automation, mail, report, WhatsApp,
  approval and dashboard forms, and the role, recycle bin and database setup
  screens. They show a message instead.
- Bulk and single delete no longer show database or Python error text.
- A report whose model no longer exists no longer crashes the report page.
- Home charts and the default home Reorder button keep working when the
  JavaScript translation catalog does not load.
- Texts that stayed English in other languages (report field labels, pivot
  headings, campaign tabs, currency names, select2 messages, chart tooltips) are
  translated, and the French, German and Arabic files are refreshed.

### Security

- The dynamic create view takes the required add permission from the target
  model only, ignoring a permission passed in the request, and refuses the
  `is_superuser`, `is_staff`, `password`, `groups` and `user_permissions`
  fields.
- The list view bulk delete checks the delete permission before every form and
  action.
- The Twilio TwiML endpoint requires the provider's webhook signature and gives
  the same empty 403 for an unknown provider, another provider type and a bad
  signature, so it no longer shows which providers exist.

## [1.20.0] — 2026-12-14

### Breaking

- Scheduled exports moved from the core app to the mail app. `ExportSchedule`
  is now `horilla.contrib.mail.models.ExportSchedule`, the urls are
  `mail:schedule_*` instead of `core:schedule_*`, and the Celery tasks are
  `horilla.contrib.mail.tasks.*`. Run `python manage.py migrate` before using
  this release. Mail migrations `0011` to `0014` and core migration `0019` are
  hand-written: they rename the table in place, move the content type and the
  recycle bin rows, and give each schedule a default mail server, so no
  schedule or permission is lost.
- The per-user view settings moved into their own tables. Core migrations
  `0017` and `0018` are hand-written: they copy the saved split view fields
  and Group By choices into `SplitViewFieldVisibility` and
  `GroupByPreference` before the old rows are removed. `KanbanGroupBy` is now
  `KanbanPreference` and has no `view_type`.
- Saved home page layouts are dropped, because they were keyed by position.
  Report and folder favourites are now personal, and existing users start with
  an empty Favourites list.
- Extensions: `register_historical_trend` is replaced by an abstract
  `HistoricalTrendModel` proxy declared in the app's own `models.py`.
  `DefaultDashboardGenerator.my_components` is removed in favour of component
  `scopes`. The `booking_submitted` signal is removed in favour of the
  `meeting.scheduled` event. `Report.is_favourite` and
  `ReportFolder.is_favourite` are replaced by `favourited_by`.

### Added

- Admin, Manager and My home dashboards, with a dashboard switch, a remembered
  choice, a layout saved per dashboard by component key, and `scopes` on each
  component. My Dashboard has Pending Approvals, Pending Reviews and Upcoming
  Bookings tables, target progress and a My Win / Loss chart.
- Forecast charts on the home page that follow the Forecast Type: Target
  Progress, Target vs Achieved, Cumulative Achievement vs Target and Forecast
  Coverage.
- Dashboard components with optional AND and OR conditions, relative dates and
  date windows, a Current User condition, date and number groupings, Top N and
  Row Limit, funnels, Divide By, number columns, and Gauge, Clustered Column,
  Multi Line and Stacked Target charts with a target from a provider or a
  Target Field.
- Reports: funnel charts, a second chart measure, Show Largest Groups, the Is
  Me operator and week, month, quarter and year operators, joined report types,
  historical trend reports with a daily snapshot job, and a curated set of 33
  default reports grouped by folder.
- Kanban card fields chosen by each user (up to 5, with field icons), several
  saved Group By fields, fold and unfold for Kanban columns, and a Chart layout
  on the Activities page.
- A Not Equals operator for number, date, choice, foreign key and other
  conditions, and filters on many-to-many fields.
- Import: Match by (Name, ID or a model's `IMPORT_MATCH_FIELDS`) for foreign
  keys, and a time zone choice for the file's dates.
- One-to-One team booking with automatic or manual assignment, optional
  confirmation, auto cancel, a mail server per booking page, and meeting links
  from the assigned person's own account.
- WhatsApp voice notes, a Load Bot Rule action for default bot rules, and a
  default bot rule that creates a lead for a new number.
- A generic events system in core (`emit`, `on_event`, `capture_events` and
  the `list_events` command). Leads react to `meeting.scheduled`.
- AllRatesToday (ECB) as an exchange rate source that can be picked as the rate
  source. It is not part of the automatic fallback.
- `register_target_provider`, `register_table_extras`, `register_report_funnel`
  and `FIELD_ICONS` for extensions.

### Changed

- Scheduled exports are sent through a chosen outgoing mail server and record
  whether the last run succeeded or failed.
- The import reads dates, times and numbers like the create form, saves each
  record with `save()`, checks values like a form, needs the change permission
  for updates, and is limited to 10 MB and 10000 rows.
- The forecast table is laid out like a Group By view, opens on the current
  quarter, and uses the Currency Management format.
- The list, split view, Kanban card and detail field pickers share one
  `FieldSelectorView`, and refuse to save fewer fields than each view needs.
- Kanban and card view cards are more compact and show a title with three
  relevant rows.
- Settings sits in the sidebar below My Jobs instead of a floating button.
- Report and folder favourites are personal to each user.
- Home cards open the records they counted. Tasks Today counts every task due
  today.
- Records waiting for approval or review are left out of dashboard counts.

### Removed

- Five report views that nothing in the interface called.
- The Group By Settings action on the Group By layout.
- `SaveDetailFieldsView`, `ResetDetailFieldsView` and `ResetColumnToDefaultView`
  (the URL names stay and point at the shared views).

### Fixed

- Malformed ids no longer cause a server error in the recycle bin bulk actions,
  permission assignment, the duplicate merge, workflow actions and time
  triggers, theme changes, the forecast target help text, and the calendar
  preferences.
- A failed bulk export shows a message, and a single selected record no longer
  crashes it. The Schedule button works with a long column selection.
- Exports include display columns such as Status and Related To, and a related
  record is exported by name.
- Removing every field in the List Fields dialog no longer breaks the list.
- Imports no longer shift date-times into UTC, save Excel empty cells as
  "nan", lose the first column of an Excel CSV, or change records they should
  not.
- A holiday no longer requires Created By and Updated By.
- Lead Stage options show in list filters for users with only view own access.

### Security

- The note detail, search suggestions, tour panel, call access roles and
  converted lead list need login and an HTMX request.
- A call log is authorized by its own record.
- WhatsApp API clients cannot create or move records into another company.
- The report filter row pages need the report permission and an HTMX request.
- Uploads to notes and attachments are checked, and the My Holidays detail is
  limited to the holidays that apply to the user.

## [1.19.0] — 2026-12-04

### Breaking

- Lead and opportunity stages no longer have an `is_final` column. `stage_type`
  (`open`, `won`, `lost`) replaces it, and `is_final` stays only as a read-only
  property. Run `python manage.py migrate` before using this release. The lead
  migration (`leads/0012_lead_stage_type_replaces_is_final`) and the opportunity
  migration (`opportunities/0008_opportunity_stage_type_replaces_is_final`) are
  hand-written data migrations, not the generated ones: they convert the stages
  before the column is dropped. See
  [lead stages](docs/horilla_crm/leads/lead_stages.md) and
  [opportunity stages](docs/horilla_crm/opportunities/opportunity_stages.md).
- Extensions that read `non_editable_fields` on a Details tab should call
  `get_non_editable_fields()` instead.

### Added

- Closed dialog on the lead pipeline: convert the lead or mark it lost with a
  reason from a per-company list, managed under Settings, Lead, Lost Reasons.
  The lead Kanban has a Converted column that asks for the reason or the
  conversion on drop.
- `HorillaSelect`, one dropdown widget with a placeholder that fits the field
  and a clear button, and the shared `{% error_box %}` tag.
- Import wizard with a field mapping list, themed steps, a result page, and a
  choice to skip mapping errors.
- Boolean custom field type, and custom field requirements managed from
  Field Requirements.
- Inline booking status change with a reason when cancelling.
- Rebuilt WhatsApp Bot Rule builder with the Horilla navbar and layout switch.
- Description under each dashboard component, and favourite stars that toggle
  in the browser for dashboards, folders and reports.
- Select all on the export column lists, and drag and drop for the column and
  field selectors.
- `get_non_editable_fields()` on Details tabs, `get_display_name()` on leads,
  and public `get_missing_convert_targets()` and `process_*` steps on the lead
  convert view, so extensions can change them.

### Changed

- Every list, tab, link and settings page checks the permission of what it
  manages. A record's tabs, notes, attachments, related lists, mail, calls and
  cadences follow the record's own access, including per-record grants, parent
  records and own-record permissions. Controls a user cannot use are hidden.
- The Leads by Stage and Deals by Stage charts count every record that reached
  a stage and leave lost records out.
- Stages are ordered open stages, Converted or Closed Won, then Lost, and each
  company keeps one won stage.
- Forms show required stars, one standard error per field, and the shared error
  box. Dropdowns show one empty option with a placeholder.
- A list row, Kanban card or card view item opens the record from anywhere on
  it. A Kanban move no longer redraws the board.
- Set Target preselects the period and type, and a role's target is split among
  its lowest roles. Targets follow the forecast target permissions.
- Home tiles show only records the user may view.
- Mails to wrong addresses are marked Bounced, and bounce notices stay out of
  the Inbox.
- Calendar, login history and Working Hours use the user's date and time format.
  The timeline follows the company's fiscal year.
- This Week and This Month follow the Shamsi calendar for a user on it.
- WhatsApp model names are prefixed with WhatsApp in permission lists.

### Fixed

- Refused Kanban moves stay on the board, owner columns are scoped to the
  company, and large group-bys stay fast.
- A converted lead keeps Related Lists read-only, and cadence enrolment and
  duplicate merges are blocked on locked records. A merge needs change access
  to every record.
- The notification list no longer grows with the number of notifications.
- Import accepts text fields, falls back for invalid numbers, and one bad row
  no longer fails the whole import.
- Dark mode no longer turns profile photos into white discs.
- The browser no longer restores integration switches to an old state.

## [1.18.2] — 2026-11-27

### Added

- Product tours for the main CRM pages, and for Settings and My Settings. A
  step is skipped when its target is missing.
- Shift Hours on My Settings.
- Forecast targets for a whole role. One total is split among the users in
  the role, or across the role and the roles under it. A manager sees their
  team's forecast.
- Notes and attachments as a chat: an inline composer, in-place editing, and
  pinned entries.
- A model-specific note can be shown in the delete modals.
- Demo booking pages and bookings, and demo approval jobs, review jobs and
  reports.

### Changed

- The home page is a short set of KPIs, charts and tables. Each one answers
  a question.
- Set Target For is one choice: User, Role, or Role Hierarchy.
- Leads, Opportunities and Campaigns open on the Kanban view.
- A lead requires a title. The other lead fields can be left blank.
- Lead assignment skips users who are unavailable.
- The converted-lead window shows the new account, contact and opportunity.
  Converting a lead does not start an approval.
- A form with errors lists the fields to check. Long forms scroll, and
  single-form modals are taller.
- Import field mapping uses plainer wording, and the import window is wider.
- Fiscal year dropdowns hide the blank choice. Alias and legacy time zones
  are hidden from the time zone list.
- The active company is read in one place.
- Demo data uses linked records and dates counted from the day it is loaded.
  Loading it does not fire workflow rules, lead assignment or cadences.

### Fixed

- Holiday dates are checked on each field, and a date already used as a
  holiday is refused.
- Shift hour breaks and half-filled days are checked on the field. The
  timing column is wide enough for Different Hour Per Day.
- Dashboard component fields include created and updated.
- The calendar side panel keeps a fixed width, and the grid uses the rest.

## [1.18.1] — 2026-11-20

### Breaking

- WhatsApp: an incoming webhook is accepted only when its Meta signature
  matches the account's **App Secret**. An account with no app secret has its
  webhooks refused (403), so inbound messages and delivery statuses stop until
  the secret is entered. Open **Settings → WhatsApp**, edit each account and
  enter the app secret from Meta's App settings → Basic.

### Added

- Product Tour: guided walkthroughs of the CRM screens, including Home and
  Leads. A step is skipped when its target is missing, and table steps are
  skipped on an empty list.
- Currency Management: pluggable rate sources, a scheduled refresh, and rate
  history.
- A company chooses its languages. User language options are limited to those
  languages.
- Named date-range presets for history and dashboards (today, yesterday, this
  week, this month), plus a custom range.
- Shared status badge, breadcrumb trail, and `hx_anchor` sidebars for
  dashboards and reports.

### Changed

- Edit Details validates like the form and shows errors under each field. The
  Edit action is dropped from detail pages.
- Opportunity Probability and Expected Revenue refresh live in Edit Details.
  Expected Revenue clears when Amount is empty.
- Bulk update can link country and state and limit a field's options.
- Long titles truncate in the detail header, breadcrumbs, and list cells.
  Field help text shows as an info icon.
- A new company appears in the header as soon as it is saved.
- The company switcher fits long names. Page dropdowns stay below the fixed
  header.
- WhatsApp inbox empty states use the shared empty state, and the WhatsApp
  channel stays on automations.
- Call access-control cards match the other settings cards.
- Inline edit shows yes/no switches and form-only fields.

### Fixed

- WhatsApp verifies the Meta signature on incoming webhooks, checks access on
  conversations with no linked record, and enforces API permissions and
  company scope.
- Notifications for records outside the active company stay hidden.
- `CompanyFilteredManager` fails closed when no company can be resolved.
- Calendar unavailability accepts an end time earlier today. An earlier day
  is still refused.
- Dashboard table components load their columns when the type changes to
  table. Empty Leads charts on the home page keep their titles.
- A custom field's applied-filter chip shows the field name. A new form
  layout opens in edit mode.
- The import popup is fixed, and a user's preferred currency stays in their
  company.

### Upgrading

Run the migrations. They add the company currency settings, the rate source on
dated conversion rates, the Product Tour record of which tours a user has seen,
and the WhatsApp account app secret. Enter the app secret on each WhatsApp
account (see Breaking).

## [1.18.0] — 2026-11-13

### Added

- WhatsApp: a company connects its own WhatsApp Business account in
  **Settings → WhatsApp** and tests the connection before anyone sends. Horilla
  does not ship a provider. The record's Activity tab shows the live
  conversation, and a reply is sent in the background. Templates and flows are
  managed in Settings, and bot rules decide the automatic replies.
- Message Automations: an automation can **Send as WhatsApp Message** through a
  connected account and an approved template. The number comes from the record
  or from a related contact.
- Get started: the home page opens with a setup guide named for the company.
  Each app adds its own steps (company, roles and users, mail server, lead and
  opportunity stages, import leads). It can be skipped, dismissed and brought
  back.
- Search: global search suggests matches as you type and offers quick filters.
  List search filters by field, and the applied filters stay in the navbar.
  Dashboards, reports, mail, calls, booking, approvals and reviews use the
  same search.
- Workflow: a time trigger can repeat while the record still meets the rule,
  and an edit rule can run only when the record enters its criteria (#105,
  #111).
- Cadences: task and call follow-ups can be assigned to the record owner
  (#106).
- Leads: **Round Robin** assignment, and **Allow Owner Reassignment** to lock
  the owner a rule just set.
- Opportunities: a message can go to the primary contact (#109).
- Activity: other apps can add their own tabs on the Activity tab.

### Changed

- The automations settings entry is **Message Automations**. The recipient
  picker follows the selected channels, and each channel keeps its own
  recipients.
- A cadence's automatic run stops when the record no longer meets the
  conditions, and what is still pending is cancelled (#110).
- Boolean fields use a labelled two-segment control, and form labels are
  semi-bold.
- View-own includes the user and their team. Delete-own lets a manager delete a
  subordinate's records, and a delete stays in the active company.
- The company column shows only when all companies is on. Company, call,
  calendar and meeting settings ask for an active company instead of failing.
- A record's History shows a mail's outcome and hides notifications. Merge
  compare hides additional info and company.
- A logged call is labelled **Call**, and the task list loads once so the
  Completed sub-tab stays selected.

### Fixed

- Each ASGI call runs in a fresh context, so a worker no longer keeps the
  previous request's context and deadlocks (#108).
- Converting a lead checks permission, and Select Existing stays in scope.
- Charts show the donut total, and chart values are escaped. User Picker and
  Select2 stay inside the user's permissions and company.
- The selected Select2 option uses the same highlight as the hovered one.
- Timeline and opportunity form tests follow the current code (#112).

### Upgrading

Run the migrations. WhatsApp adds its own tables for accounts, templates,
conversations and bot rules. Existing automations are unchanged until a
WhatsApp channel is selected.

## [1.17.2] — 2026-11-06

### Breaking

- Converting a lead needs **Can Convert Lead** or **Can Convert Own Lead**.
  Grant them to the roles that convert leads.
- Telnyx and SignalWire call providers need a webhook secret. An active
  provider saved without one refuses every callback until the key is added.
  Twilio signs with the Auth Token.
- A blank or placeholder `SECRET_KEY` is replaced by a key stored for the
  install. Set `SECRET_KEY` yourself when more than one server must share it.

### Added

- Edit on the page: company, branch, user and My Profile details show
  read-only sections and switch to the form in place. The user page has
  **Details** and **Login History** tabs.
- Reports and dashboards: a report's **Detail Table** can be added to a
  dashboard with that report's filters, and chart components made from a
  report use its filters. Activities can be report fields and dashboard
  components.
- Google Calendar, Google Meet and Team Selling access can be limited to all
  users, specific roles or specific users. Existing companies stay on **All
  Users**.
- Workflow actions, cadence follow-ups and automations can send through a
  channel another app registers (#97, #98).
- Conditions: rows can join with a logical operator and hold several values.
  Pickers offer a user's department, role and company, and the audit fields.

### Changed

- Rows, exports and dashboard tables in reports follow the list's rule: view
  sees every record, view-own sees owned records and records granted another
  way.
- Only one lead assignment rule stays active per company. The web-to-lead
  builder lists fields when the company has no saved form (#99, #100).
- Opportunities: the email field is on the create and edit forms, and the
  closed-stage popup defaults to Closed Won.
- Fiscal years rebuild only when their structure changes, and the preview
  opens in the full-page calendar.
- Changing language keeps the current page. Mail history, the phone sign-in
  link and the password-reset subject use the product name from branding.
- Short keys search matches the page title, path, key and command.
- Jalali timeline uses Shamsi months and seasons. Form layouts have Cancel in
  the navbar and ask before discarding.

### Fixed

- Call provider webhooks with no verification key, or a signature that does
  not match, are refused. Click-to-call is limited to users who may use calls.
- HTMX sends the CSRF token from the live cookie, so a sign-in in another tab
  does not make every later save fail.

### Security

- Uploaded files require a login. A known media URL is not served to a
  signed-out visitor.
- Failed sign-ins are limited on the page, the admin login and the token API.
  A correct password clears the counters for that username. If the counter
  store cannot be read, the sign-in is refused.
- The user API lists and writes users in the requester's company. A superuser
  still sees every company.

## [1.17.1] — 2026-10-30

### Added

- Cadences: enroll a record in a cadence by hand and un-enroll it from the
  record's Cadence tab; a cadence can have several first follow-ups. Accounts,
  campaigns, contacts, leads and opportunities can all use cadences.
- Mobile: edit a record's fields on the phone (#85), and a **Mine / Team**
  switch on the Agenda (#87).
- Booking: public booking pages can be embedded on any site, explain why a date
  or slot is blocked, and are reused for rescheduling.
- Leads: spam protection on the public web-to-lead form.
- Generics: fiscal period, quarter and year relative date filters, and one
  shared `{% btn %}` tag for primary and outline buttons.
- Automations: **+ Add** creates a mail or notification template from the
  automation form.
- Role: hierarchy actions on the role list, ordered by level.

### Changed

- Generics: the history date filter is now a date-range dropdown, and history
  keeps only the link events of related records. Chart axes offer only
  relevant fields. Mail, notification and note editors share one rich-text
  editor and one Insert Fields view. Related lists show a title and
  description. Datetime filters match by date.
- Buttons and confirm modals use the shared primary and outline styles, with
  **Cancel** instead of a close icon.
- Mail: the sender name logic is corrected, and the server settings explain
  each field.
- Contacts and Opportunities: the relation **Role** is labelled **Customer
  Role**.
- Duplicates: the default rules show separate create and edit messages.
- Approvals: pending approvers can use Edit Details without the change
  permission.

### Fixed

- Generics: owners with change-own access can use Edit Details (#81), and Edit
  Details shows an error under its field right away (#83). Delete reassign
  targets stay in the active company, each list has its own loading indicator,
  and the export spinner stays hidden until an export runs. The `{% btn %}`
  tag works on Django 6.0.
- Mobile: tests no longer hard-code the static URL (#86).
- I18N: Persian translations for the generics messages (#84), and for the
  strings whose capitalisation changed.
- Scoring rules: operators, logical joins and condition values display
  correctly.
- Role: hierarchy chart controls, the View Users modal and company scoping when
  adding users.
- Reports: the close button shows as soon as the edit panel opens.
- CRM: View Hierarchy keeps the parent in the breadcrumb; lead and opportunity
  stage modals use the modal header and theme styling.
- Theme: outline buttons and badges follow the theme colours in the dark theme.
- Core: the fiscal year form updates Start Date Day when Week Start Day changes.

### Upgrading

```bash
docker pull horilla/horilla-crm:1.17.1
```

Migrations run automatically when the container starts. They add the cadence
enrollment table, drop the unique first follow-up constraint on cadence
follow-ups, and update field labels and help text; no existing data is
removed.

Horilla CRM 1.17.1 requires **Django 6.1 or later**. The Docker image already
includes it. If you run from source, reinstall with
`pip install -r requirements.txt`, which also moves `django-timezone-field` to
7.2.2 and `djangorestframework` to 3.18.3, the releases that support Django 6.1.

## [1.17.0] — 2026-10-24

### Added

- Mobile: optional phone mode under `/m/`, **off by default**, with Records,
  Today, log activity and Agenda. Leads, contacts, accounts and opportunities
  opt in from `mobile.py`, and the Jalali date pickers load on the phone layout
  too.
- Generics: group-by bulk actions, matching the list view.
- Core: recycle bin **No expiry**; edit and delete dated exchange rates.

### Changed

- Generics: **Expand All** opens group rows in the viewport and continues as
  the user scrolls, including nested groups one level at a time.
- Activity: `OWNER_FIELDS` includes `participants` and `meeting_host`.
- Business Hours: **Week Start Day** is removed. It had no effect on business
  hours; Fiscal Year keeps its own.
- Auth: a signed-out HTMX request gets **204** and `HX-Redirect` to login.
- Calendar: the grid rebuilds after a reload; toggling Google sync to its
  current state warns instead of saving again.
- Meeting: admin and user actions require integration to be enabled.
- Booking: users with only view-own access see My Bookings and their meeting
  activities.
- Cadences: report and navbar require `cadences.view_cadence`.
- CRM: related forms require change access on the parent record. Scoring
  rules require view permission. List rows show five actions.
- Opportunities: splits, team and contact roles require change access on the
  opportunity.

### Fixed

- Persian translations and RTL layout fixes for the pages added in 1.16.0 (#71).
- Core: Horilla 404 for `Http404`; circular role hierarchy; the last
  superuser cannot be removed from a stale page.
- Calls: access and provider changes are blocked when integration is already
  disabled.
- Mail: Test Mail on a deleted server shows the missing-record message.
- Reports: Excel export converts lazy field labels to strings.
- Approvals: Edit Details follows the edit policy, and the detail page stays
  after a reload.
- Dashboard: **Set to Default** is hidden when the home layout already matches.

### Security

- Dependencies: Pillow is updated from 12.2.0 to **13.0.0**, which fixes five
  critical image-decoding vulnerabilities (CVE-2026-112393, CVE-2026-112398,
  CVE-2026-112403, CVE-2026-112900, CVE-2026-96639). certifi is updated from
  2025.11.12 to **2026.10.23**, which drops the emSign root certificates
  bundled with compromised intermediate CA keys (GHSA-6q48-6c7w-9gw2). The
  release image scan fails on critical findings, so the 1.17.0 image is
  published with these versions.

### Upgrading

```bash
docker pull horilla/horilla-crm:1.17.0
```

Migrations run automatically when the container starts. One drops the Business
Hours **Week Start Day** column, so any value set there is discarded.

The mobile app is not part of the default `INSTALLED_APPS`. To turn it on, add
`horilla.contrib.mobile` to `INSTALLED_APPS` in
`horilla/settings/local_settings.py`; see `docs/horilla/contrib/mobile/mobile.md`.

## [1.16.0] — 2026-10-16

### Breaking

- **Custom Fields, Field Requirements and Form Layouts are now one app, Field
  Management** (`horilla.contrib.field_management`). Existing data, roles and
  permissions move across automatically on `migrate`. Custom code, plugins or
  bookmarks that use the old `custom_fields`, `horilla.contrib.field_requirements`
  or `horilla.contrib.form_layouts` imports, app labels or URL namespaces must switch
  to `field_management`. Settings URLs now live under `field-management/`, and
  custom field URL names are prefixed `custom_fields_`.

### Added

- Field Management: **Full Width** option for custom fields and form layouts;
  the Form Layout page is rebuilt as a list with search and New; custom fields
  now work in conditions, reports, dashboards, grouping, filters and import.
- Leads: **Apply assignment rule** option on lead create forms; Email to Record
  configurations can assign leads using rules and fill the lead name and
  requirements from the mail; the Inbox asks for an owner when an email is added
  as a Lead or Contact.
- Generics: a record can show another record's activities, notes and emails and
  be read-only; per-user **Add Column to Split View**; long values on the details
  tab collapse behind **Show more**; many-to-many user fields show in a dialog
  with pills.
- Calendar: activity **assignees** modal with user pills and search.
- Calls: call log details open in a modal; provider setup guides clarified.
- Extension points for fields that are not model columns, evaluated through a
  generic hook and labelled in rule details.
- Persian translations for 68 new strings (Inbox, Email to Record, calendar
  filters, review triggers and more) and RTL layout fixes for the calendar and
  the Inbox preview (#67).

### Changed

- Settings: one **Field Management** menu with Custom Fields, Form Layout and
  Field Requirements replaces three separate entries.
- Email to Record: "Lead Owner" is now **Owner**; configurations keep the owner
  they had.
- Calendar: multi-day events show in the all-day row and past unavailability is
  blocked; the page script moves to a static file and `views.py` is split into a
  `views/` package.
- Meeting and Calls: allowed users and roles modals show pills with the standard
  search bar.
- Automations: date and time fields in emails and notifications render in each
  recipient's own timezone.
- Core: notification templates can be enabled for Activity.
- Developer: `horilla.auth.mixins` re-exports `LoginRequiredMixin` and the apps
  import it from there; the filter panel toggle moves into `global.js`.

### Fixed

- Generics: deleting a record from its own detail page returns to the list instead
  of a 404 page (#64); the user picker's Select All and filters work across pages;
  selected users stay visible and listed first; the detail modal closes when the
  record no longer exists; checkbox fields span both columns only when full width.
- Notifications: the dropdown stays open on mute and mark-all-read; a missing
  notification shows an error instead of failing.
- Mail: self-opens and direct visits are no longer counted as email opens; the
  outgoing server form needs add permission; Inbox delete requires HTMX.
- Activity: the form's related-object choices are limited to records the user can
  view.
- Calendar: the detail URL and menu section survive a refresh; marking complete
  needs change permission; the assignees modal needs activity view permission.
- Calls: the Call History empty state no longer covers the tab buttons.
- Dashboard: toggling the default dashboard without permission shows the 403 page.
- Leads: assignment rule conditions limit Assign To to the company; conversion
  fields have readable names in History.
- Field Management: Kanban group settings no longer crash without an app label;
  custom layouts are skipped on partial forms that declare their own fields.
- Core and static: the Roles and Permissions view stays inside the settings card;
  settings pages show a scoped loading spinner and no longer highlight a main menu
  item.

### Security

- Dependency: PyJWT is updated to 2.15.1, which fixes GHSA-42vr-xj54-vc7v and
  GHSA-x33g-cr3x-6449 (#65).

### Upgrading

```bash
docker pull horilla/horilla-crm:1.16.0
```

Migrations run automatically when the container starts. Existing Custom Fields,
Field Requirements and Form Layouts are renamed in place into Field Management
with their rows, ids and permissions intact, and a database from before 1.15.2
also gains the date columns custom field values now need. Email to Record keeps
each configuration's owner, and existing configurations keep assignment rules
switched off; new ones default to on.

When running from source, run `python manage.py migrate` and do not delete or
regenerate the migrations: Field Management's initial migration is what carries
existing data across.

## [1.15.3] — 2026-10-09

### Added

- Mail: generic **Inbox** for fetched incoming mail (preview and row actions).
- CRM: Email-to-Record creates **Contacts** as well as Leads via Inbox.
- Calendar: **Mine / Team** toggle, so a manager sees what is scheduled for the
  team (exactly the activities they can already open in All Activities, with no
  new permission); **Team members** filter (user picker), **status** filter, and
  filtered members' unavailability in the Team view.
- Automations: optional **edge-trigger-only** firing for on_update rules;
  Opportunity pre-save amount for amount-edge automations.
- Approvals: block the detail view while a record is pending approval.
- Reviews: **Create/Edit** triggers on review processes.

### Changed

- Calendar: rebuild custom calendars around module activities with event text
  colors; all-day activities are date-based and span whole days.
- Activity: related-record and custom calendar modules limited to opted-in
  models.
- Generics: forms can hide specific condition-row fields; condition Operator
  narrows by field type for content-type field names.
- Core: user-picker Select All selects every filtered user; Select2 on
  boolean/choice value fields; demo-data load when CRM modules are disabled.
- Extensions: LoginHistory uses `_inherit_model` instead of a monkey-patch.
- Booking: settings label renamed to **Booking Pages**.

### Fixed

- Generics: detail Next/Previous when disabled; duplicate breadcrumbs; hide
  non-editable detail/filter fields; cross-company users in owner dropdowns;
  bulk delete/export/update dispatch; GFK History diffs; export column
  selection (including empty selection).
- Generics: users with only `change_own_<model>` can open the edit form on their
  team's records (subordinate roles and `assigned_to` owners) instead of getting
  a 403 page behind a visible Edit button.
- History tab: entries are grouped under the day shown in the viewer's timezone;
  date and time values inside changes follow that timezone; a related record's
  creation row shows its status and type as created; "Updated At" and
  "Updated By" are no longer listed as changes, and empty rows and empty days
  are hidden; empty values show `--` instead of `None`; the actor gets its own
  row after a multi-field edit; edit/create labels are translated into Persian;
  diff arrows point at the new value in RTL.
- Calendar: same activity on both custom and standard calendars; all-day
  creation and navigation; action-button layout; unchecked calendar types and
  **Display This Only** stay as set after a reload; type menus open on screen in
  RTL.
- Activity: Assigned To for all types; Related To save from Edit Details;
  related-record breadcrumbs.
- Automations: blank `created_by` when saving rules.
- Approvals: **Record owner** approver type in step matching.
- Calls: Call History tab gated on related-record access.
- Core: Super Users table scroll; Add User to Role modal title; role list
  description width.
- Utils: legacy table layout attributes through HTML sanitization.
- Jalali: History date-only vs DateTime timezone handling.

### Upgrading

```bash
docker pull horilla/horilla-crm:1.15.3
```

This release adds database migrations for Calendar, Mail, Contacts, Leads and
Reviews. They are additive and run automatically when the container starts.
One change is not additive: custom calendars no longer store a start, end and
display field. They now show the **activities** of the chosen module's records,
filtered by activity type, instead of the records themselves placed by a date
field. The old field settings are dropped, and existing custom calendars start
with every calendar activity type selected.

## [1.15.2] — 2026-10-02

### Added

- Generics: History tab **Show full text** toggle for full auditlog values
  (with Jalali formatting support).
- Generics: list views can opt out of the floating filter panel via
  `filter_panel_option`.
- Calendar: **Color by Type / Status** sidebar toggle; **Open Related Record**
  on activity event popups.
- Core: Holidays tab search in Company Information; Horilla navbar on Import
  Data; Docker `wait_for_db` (reads host/port from Django settings); second-
  company demo fixtures.
- Settings nav descriptions for Cadence, Workflow Rules, Review and Approval
  Processes.

### Changed

- Generics: quick filters work across view types; empty/stale filter rows are
  not rendered; detail field visibility can be scoped per record variant;
  preserve return URL after Edit All Fields.
- Custom Fields: hooks and extensions reorganized into `hooks/` and
  `extensions/` packages.
- Automations: schedule field order and clearer Run Time help text.
- Notifications: Channels push failures no longer break `Notification.save`;
  API nests a slim user serializer for sender/user details.
- CRM: opportunity owners can manage their own team without extra admin
  permissions; record edit actions default to the single-step form; company
  edit defaults to single-step.

### Fixed

- Calendar: Google credentials form validation errors; OAuth callback state
  harden (also Meeting Zoom/Teams); Google push skipped under `manage.py test`.
- Activity: Related To access/visibility; Add Column no longer offers
  unrelated fields.
- Calls: Object Call Log list no longer 500s when `object_id` is missing.
- Process: hide review jobs not assigned to the current user.
- CRM: forecast empty states, navbar, Go To Forecast Type links, and
  `#mainContent` on permission-denied.
- Generics: History tab readability/theming and stale no-op diffs; user-chip
  arrow uses primary theme color.
- Core: responsive role-members table height.

### Security

- Dependency: PyJWT is updated from 2.12.0 to 2.14.0, which fixes
  CVE-2026-102268 (CRITICAL). The vulnerable version was caught by the release
  image scan, so no image was published with it; the `1.15.2` tag points at the
  commit that includes the fix.

### Upgrading

```bash
docker pull horilla/horilla-crm:1.15.2
```

## [1.15.1] — 2026-09-25

### Added

- Generics: bulk **Edit Details** save on the record detail tab (replacing per-field
  pencil inline edit), with extension seams for Custom Fields, Duplicates, Approvals,
  and Jalali parsing.
- Generics: **Oldest First** list view type in the navbar.
- Form Layouts: offer a saved layout as an opt-in **Custom Layout** form mode on
  create and edit (alongside the default form).

### Changed

- Generics: `form_mode` replaces hardcoded multi/single-step URL switchers;
  request-cache field and per-row permission lookups; bulk export uses a hook instead
  of a global QuerySet patch; skip no-op detail/edit-all-fields saves.
- Calls and Process Builder: list-view action/visibility monkey patches replaced with
  MixinExtensions.
- Field Requirements: form overrides via the FormExtension pre-compose hook.

### Fixed

- Lead assignment rules keyed on custom fields now match on **create** (atomic
  `form_valid` so `save_m2m` completes before `on_commit`).
- Core: bulk field-permission queries memoized per request; permission messages use
  model verbose names.
- CRM: scoring `compute_score()` O(1) queries; Lead Delete for full permission;
  booking meeting link on Activity; full-permission Lead Owner and activity tabs.
- Booking: ShiftHour break windows in slots; public date-strip navigation; Join links.
- Mail: outgoing mail no longer picks an unrelated configuration.
- Meeting: Teams guest email display and real Graph errors.
- Activity: TypeError when sending meeting invite emails.
- Automations: scheduled trigger date / Run Time comparison.

### Upgrading

```bash
docker pull horilla/horilla-crm:1.15.1
```

## [1.15.0] — 2026-09-18

### Added

- **Form Layouts app** — administrators can choose, per company, which fields appear on
  the Lead and Opportunity create forms and in what order. Once a layout is saved, the
  create button opens a trimmed single-page form; edit forms are unchanged.
- Extension: `_inherit_mixin`, base-class targeting, pre-compose hooks, and
  `detail_section` composition for stacked view/form/filter extensions.

### Changed

- Custom Fields, Cadences, and Duplicates use real View/Form/Filter extensions instead
  of runtime monkey-patches.
- Related-list and history tabs reuse parent/ContentType lookups; kanban/detail
  pipelines attach `related_obj` for domain stages; per-company settings cache for
  currency and calendar/meeting/calls integration; public links use `SITE_URL`.

### Fixed

- Dashboard chart container resize after HTMX swap; Activity event due-date false
  error; Mail backend issue #39; sub-sidebar replacement when switching main
  sections; Docker Compose starts Celery only after migrations.

### Upgrading

```bash
docker pull horilla/horilla-crm:1.15.0
```

## [1.14.0] — 2026-09-11

Recorded after the fact: 1.14.0 was tagged and published without its entry, and
this section was reconstructed from the commits in the release. It is included
because this file claims to cover every release from 1.13.8 onward, and a
released, tagged, published version with no entry contradicts that.

### Changed

- Outlook token refresh moves from a `flock`-based scheduler to Celery Beat, so it no
  longer depends on a lock file being reachable and shared between processes.
- Scoring rule recalculation is offloaded to Celery instead of running inline on save.
- Outgoing mail configuration is validated before email-dependent features are enabled,
  rather than failing later at send time.

### Fixed

- **Outlook integration could not send mail** ([#37](https://github.com/horilla/horilla-crm/issues/37)).
- Outlook token refresh could race across worker processes and invalidate the token.
- Calendar events and save-preference endpoints returned 500.
- Saving a workflow action or time trigger with an invalid rule raised `NoReverseMatch`.
- Saving a final lead or opportunity stage with no order crashed.
- Adding a default opportunity team with an invalid form crashed.
- Five fragment-only endpoints (settings search, the three user-picker views, and
  dashboard component table data) rendered bare unstyled HTML when opened directly;
  they now require HTMX like the rest of the project's fragment endpoints.
- Reports showed more than one empty-state message when a report had no data.
- Long unbroken values overflowed the detail-view grid.

### Upgrading

```bash
docker pull horilla/horilla-crm:1.14.0
```

## [1.13.8] — 2026-09-05

### Added

- **Field Requirements app** — administrators can configure required and optional fields
  per company for supported CRM models such as Leads and Opportunities.
- Granted-access permission framework: users explicitly granted access to a record can
  act on it according to their assigned permissions without being the owner.
- Opportunity Team permissions gain dedicated read, edit and owner-level handling.
- Shared UI components: My Settings shell, empty-state components, active toggle.

### Changed

- Streaming-based CSV, XLSX and PDF exports.
- Database indexes added on frequently filtered and grouped fields; forecast period
  matching optimised; company list cached.

### Fixed

- Forecast pagination, history rendering, authentication fixes, and Exotel and Outlook
  integration error handling.

### Upgrading

```bash
docker pull horilla/horilla-crm:1.13.8
```

[Unreleased]: https://github.com/horilla/horilla-crm/compare/1.17.1...HEAD
[1.17.1]: https://github.com/horilla/horilla-crm/releases/tag/1.17.1
[1.17.0]: https://github.com/horilla/horilla-crm/releases/tag/1.17.0
[1.16.0]: https://github.com/horilla/horilla-crm/releases/tag/1.16.0
[1.15.3]: https://github.com/horilla/horilla-crm/releases/tag/1.15.3
[1.15.2]: https://github.com/horilla/horilla-crm/releases/tag/1.15.2
[1.15.1]: https://github.com/horilla/horilla-crm/releases/tag/1.15.1
[1.15.0]: https://github.com/horilla/horilla-crm/releases/tag/1.15.0
[1.14.0]: https://github.com/horilla/horilla-crm/releases/tag/1.14.0
[1.13.8]: https://github.com/horilla/horilla-crm/releases/tag/1.13.8
