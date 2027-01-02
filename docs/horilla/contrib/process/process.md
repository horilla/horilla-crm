# Horilla Process apps — deep dive (`horilla.contrib.process.*`)

Parent package **`horilla.contrib.process`** bundles two independent Django apps that share no single `AppLauncher`—each has its own `apps.py`, migrations, and URL namespace.

---

## Approvals (`horilla.contrib.process.approvals`)

### Purpose

Generic **multi-step approval** engine: rules bind to any model registered under the **`approval_models`** feature, with steps, approvers, conditions, running **instances**, and immutable **decisions**.

### `ApprovalsConfig`

| Setting | Value |
|---------|--------|
| `name` | `horilla.contrib.process.approvals` |
| `label` | `approvals` |
| `url_prefix` | `approvals/` |
| `url_namespace` | `approvals` |
| `auto_import_modules` | `registration`, `signals`, `menu` |

### Feature registration (`registration.py`)

```text
register_feature("approvals", "approval_models", auto_register_all=False)
```

`auto_register_all=False` means **opt-in only**—each business app must register eligible models; nothing is auto-approved globally.

### Model stack (summary)

| Model | Role |
|-------|------|
| `ApprovalRule` | Template: which `ContentType`, trigger events, active flag. |
| `ApprovalProcessRule` | Links rules into ordered processes. |
| `ApprovalStep` | Approver role/user, ordering, SLA hints. |
| `ApprovalCondition` | Field-level gating before a step fires. |
| `ApprovalInstance` | Live state machine row for one target object. |
| `ApprovalDecision` | Who approved/rejected, timestamps, comments. |

### UX integration

- Detail views may embed approval status via generics tabs or partials (`templates/` under approvals).
- Menu entries open approval job queues for managers.
- Approval job and history details open through **`approval_detail_page.html`**, which loads the detail fragment over HTMX on direct page loads.
- List views that hide rows with a pending approval instance cast object ids consistently when excluding pending PKs (avoids type-mismatch misses between `str`/`int` id sets).
- **`ApprovalListVisibilityExtension`** (`MixinExtension` on list views) replaces earlier monkey patches for pending-approval row visibility; **`ApprovalGuardBulkEditExtension`** (`_inherit_view` on `UpdateAllFieldsView`) blocks bulk Edit Details when an approval guard raises.
- **`ApprovalDetailVisibilityExtension`** (`MixinExtension` on `HorillaDetailView.dispatch`) blocks the detail view while a record has an active **pending** approval. The user is sent back to the list with a message. The pending approver is not exempt from that block; they act from the Approvals screen, and can use Edit Details without the change permission. Rejected records stay hidden from lists and are not blocked on the detail view by this extension.
- Approval and review details show condition values with `get_condition_value_display`.

### Dashboard components (week of 2026-12-07, commits `870d19e34`, `e7fdab2ff`)

`approvals/dashboard.py` and `reviews/dashboard.py` feed the home dashboard and the custom dashboard components:

- `pending_approvals_of(user, queryset)` (approvals): the approvals in `queryset` that wait for `user`'s decision — `status="pending"`, `is_active=True`, and the user matches an approver of a still-open step (`get_pending_user_steps` + `user_matches_approver_step`: named user, role, record owner or delegate). Only the user's own count, even for an admin who may see every pending approval in My Jobs. `create_pending_approvals_table` uses it (returns `None` when nothing is pending) with the same Respond action as `ApprovalJobListView.actions`.
- The home cards are registered with `"scopes": ["my"]` and `"own_data": True` for Pending Approvals, and with orders `0.1` (approvals) and `0.2` (reviews) instead of 90 and 91, so they sort first. The review table now reads `ReviewJob.objects` (company scoped) instead of `ReviewJob.all_objects`.
- `register_table_extras(...)` (`horilla.contrib.dashboard.table_extras`): lets a dashboard **table component** show extra columns and actions for a model. For `ApprovalInstance`: column `("content_object", "Record")`, the Respond action, and `own_records=pending_approvals_of` so the table lists what waits for whoever opens the dashboard (a user need not be allowed to view every approval). For `ReviewJob`: column `("record", "Record")` and the Review button of `ReviewJobListView.actions`.
- `ApprovalInstance` and `ReviewJob` are registered for the `dashboard_component` feature (`register_model_for_feature(..., features=["dashboard_component"])`) in each app's `registration.py`.
- The Approved, Rejected and Pending pills in `review_job_modal.html` and `review_job_field_modal.html` now use the shared `{% status_badge %}` (green, red, gray) instead of hand-written markup (commit `a6241a5ec`).

### Permissions

- **Rules follow the approval process.** `ApprovalProcessRule`, `ApprovalStep` and `ApprovalDecision` are `@permission_exempt_model`, so their own add/change/delete permissions do not exist. Adding a rule (navbar button, compose form, field/action fragment views) needs `approvals.add_approvalrule`; editing needs `approvals.change_approvalrule`; deleting a rule from the process detail needs `approvals.delete_approvalrule` (`ApprovalProcessRuleDeleteView` sets `check_delete_permission = False`). `ApprovalProcessRuleComposeView.permission_required` is a property that picks add or change by `pk`.
- **Is Active switch.** `ApprovalRule` passes `change_permission="approvals.change_approvalrule"` to the toggle, so users without it see the switch read-only instead of the column being hidden.
- **Approval jobs and history.** `approvals/utils.py` adds `user_has_approval_model_perm(user, change=False)` (`approvals.change_approvalinstance` implies `view_approvalinstance`), `is_instance_approver`, `can_view_approval_instance` and `can_change_approval_instance` (model permission or being an approver). `ApprovalJobListView` shows every pending job to users with the Approval Instance view/change permission, otherwise only jobs the user is an approver of; the Respond button is hidden unless the user is a pending approver. The job review view opens for `can_view_approval_instance`, passes `can_respond`, and gives editable fields only to a pending approver or a user with the change permission. History list, detail, timeline and tasks tabs use `_can_view_history` (requester, approver, or view/change permission); resubmit, task status update and field edits use `_can_manage_history` (requester, approver, or change permission).
- **Approval process forms.** Fields carry help icons; saving a rule's approvers rejects a repeated approver and requires at least one (`_duplicate_approver_error`). Rule summaries and the process detail page show names (record owner, users, template titles, field and choice labels) instead of stored ids. `ApprovalInstance.requested_by` is labelled "Requested By".

---

## Review Process (`horilla.contrib.process.reviews`)

### Purpose

Structured **review cycles** (360 / performance-style) with configurable rules, participants, and **jobs** tracking progress.

### `ReviewProcessConfig`

| Setting | Value |
|---------|--------|
| `name` | `horilla.contrib.process.reviews` |
| `label` | `reviews` |
| `url_prefix` | `review-process/` |
| `url_namespace` | `reviews` |
| `auto_import_modules` | `registration`, `signals`, `menu` |

### Model stack (summary)

| Model | Role |
|-------|------|
| `ReviewProcess` | Definition: frequency, anonymity, rating scales. |
| `ReviewCondition` / `ReviewRule` / `ReviewRuleCondition` | Eligibility and scoring matrix. |
| `ReviewJob` | Concrete assignment batch per employee/period. |

### Global `post_save` handler (`signals.py`)

`reviews_post_save_handler` is connected once at import time. It checks `FEATURE_REGISTRY` at **dispatch** time (not at `ready()`), because target apps register review-enabled models after the reviews app starts. Per-model connections at startup would miss late-registered models.

### List visibility

**`ReviewListVisibilityExtension`** (`MixinExtension`) replaces earlier monkey patches that hid or filtered review-related list rows.

### Permissions

- **Review rules follow the review process.** `ReviewRule`, `ReviewCondition` and `ReviewRuleCondition` are permission-exempt. Adding a rule (`ReviewRuleFormView`, the detail navbar button) needs `reviews.add_reviewprocess`; editing a rule or the process needs `reviews.change_reviewprocess`; deleting a rule needs `reviews.delete_reviewprocess` (`ReviewRuleDeleteView` sets `check_delete_permission = False`). `ReviewProcessDetailView` passes `can_change_process` and `can_delete_process` so the controls a user cannot use are hidden.
- **Is Active switch.** `ReviewProcess` passes `change_permission="reviews.change_reviewprocess"`; users without it see the switch read-only (the column is no longer hidden).
- **Review jobs.** `reviews/views/core.py`: the Add Rule and Edit Process buttons of `ReviewProcessDetailNavbar` are left out for a negative process pk. `reviews/views/helper.py` adds `user_has_review_job_perm(user, change=False)` (`reviews.change_reviewjob` implies `view_reviewjob`), `is_review_job_approver`, `can_view_review_job` and `can_change_review_job`. The pending job list shows every pending job of the active company to users with the Review Job view/change permission, otherwise only jobs assigned to the user. Deciding, and the other job actions, need `can_change_review_job` (change permission or being the assigned approver). The review process form uses the shared red error box. `scope_to_assigned_or_owned(queryset, user)` (`views/review_job.py`) lists the jobs assigned to the user plus, with `view_own`, the jobs of records they own (`owned_record_jobs_filter`: `OWNER_FIELDS` or `created_by`, including users under them), one row per review and none when the user is an approver. `ReviewJob.is_owned_by(user)` enables the own permissions. `can_resubmit_review_field(user, job, record)` allows approvers, holders of `change`, or the record owner with `change_own` (`user_has_review_job_own_perm`); the modal, the full page and the edit-field view use it.
- **Full-page review job (v1.21.0).** The review jobs page (`ReviewJobView`) has a **Review Jobs** tab and a **Review History** tab (`ReviewJobsTabView`, `reviews:review_jobs_tab_view`). The first column of the job list opens the job in a full page, like the approval jobs; the small modal (`ReviewJobDetailView`) stays for the quick review. Views live in `reviews/views/review_job_detail.py`:
  - `ReviewJobPageView` (`review-jobs-page/<pk>/`, `review_job_page_view`): an HTMX request renders `review_job_detail.html`; a direct load gets the `review_job_detail_page.html` shell that fetches it, and a job that no longer exists shows a warning and goes back to the list.
  - `ReviewJobDetailTabView` (`review-jobs-detail-tabs/<pk>/`) holds the **Details** tab (`ReviewJobDetailDetailsTabView`, `review_tabs/job_details_tab.html`: the record's fields with a review icon next to reviewed ones, the approved count in `partials/approved_count.html`) and the **Decision Timeline** tab (`ReviewJobDetailTimelineTabView`, a `HorillaListView` of `ReviewDecision` with the columns reviewer, field, kind, comment and date, newest first). `build_job_context` builds the context both tabs share.
  - `ReviewJobEditFieldView` (`review-jobs-edit-field/<pk>/`, `review_job_edit_field_modal.html`): the record owner (or a user who may change the job) corrects a rejected field; `resubmit_rejected_field` saves the value and sends the field back to every approver. The value it replaced is kept for the timeline (`get_field_previous_value`, also set by `utils.py` when an edit reopens a reviewed field).
  - `ReviewHistoryListView` (`review-history-list/`) lists approved jobs once per review (all of them for users with the review job permission, otherwise only the user's own); `ReviewHistoryDeleteView` (`review-history-delete/<pk>/`) deletes a history row, and `signals.py` then also deletes the approved jobs of the other approvers of that review so the next approver's job does not show up in its place (pending jobs are never touched).
  - Access: `_load_job_or_404` uses `can_open_review_job` (`views/helper.py`); other helpers there are `build_review_timeline`, `describe_decision`, `get_approvers_done` (approver progress) and `safe_content_object`.
  - Model additions: `ReviewJob.approvers_all`, `get_page_url` and `get_delete_url`. Demo data in `horilla_crm/load_data/review_job.json` carries per-field decisions; `core/views/load_data.py` now also resolves relative date markers inside JSON field values.
- **Review decision ledger.** `ReviewDecision` is the one source of truth for what approvers decided; `ReviewJob.additional_info` no longer holds `field_reviews` or `review_history`. Rows are only appended: `approved` / `rejected` (the approver's decision, `value` is the value decided), `edited` (a reviewed field was changed after a decision; `value` is the value it replaced) and `resubmitted` (a rejected field was corrected). `is_current=True` marks the standing rows: a current approved / rejected row is the approver's decision on a field, a current edited / resubmitted row marks a field waiting for a new decision. `decided_by` is the user who saved it; `reviewer` is the approver's name shown in the timeline. Write only through `reviews/ledger.py`: `record_decision`, `record_reset` (edit) and `record_resubmit` lock the job row, flag the rows that no longer stand `is_current=False` and append the new row in one transaction. Read through `current_decision`, `current_status` and `pending_marker`; `_get_sibling_jobs` loads the current rows of all siblings with `attach_current_decisions` in one query. The Decision Timeline tab (`timeline_queryset`) only reads (nothing is rebuilt when it opens; `sync_review_timeline` was removed), `build_review_timeline` returns its events from the ledger, and it shows the edit or resubmission of every approver once. Writes that bypass `save()` (`QuerySet.update`, `bulk_create`) bypass the ledger rules; the Django admin still edits `ReviewJob.status` directly without writing the ledger. Migration `reviews/0007_review_decisions_ledger` copies the old JSON into the ledger, checks it job by job, and only then removes the two keys (it cannot be reversed; back up the database first).

---

## Cross-cutting concerns

- Both apps rely on **`HorillaContentType`** for polymorphic links—see [../core/models.md](../core/models.md).
- Permissions follow standard `AppLauncher` + `register_model_for_feature` patterns in each app’s `registration.py` (read files for exact model lists).

---

## Conditions on fields that aren't model columns

`approvals.utils.evaluate_condition` and `reviews.utils.evaluate_condition` call `evaluate_extension_condition` first: when an extension owns the condition's field (e.g. a user-defined custom field) the value is compared as text with the engine's own `_compare_string_operator`; otherwise the model field is read as before. Paths such as `owner__department` are read on the related record. The review-process condition dropdown (`single_form_builder`) and the approval rule dropdown use the extension field choices and the shared related-field list (department, role, company) plus audit fields, from [condition_fields.md](../generics/forms/condition_fields.md#related-user-fields-audit-fields-and-row-values).

---

## Related documentation

- Generics detail tabs embedding process widgets: [../generics/views/detail_tabs.md](../generics/views/detail_tabs.md)
- Permission registry concepts: [../core/Registry/permission_registry.md](../core/Registry/permission_registry.md)

## Changes in v1.21.1 (week of 2026-12-28)

- Approval rule forms read `steps-TOTAL_FORMS` through `posted_step_count` (`approvals/forms.py`), which limits it to 0..`MAX_APPROVER_STEPS` (100). Use it wherever the posted row count drives a loop.
- Activate and deactivate messages of approval and review processes are translatable, one message per state.
