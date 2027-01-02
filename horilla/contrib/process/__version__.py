"""
Version information for the Process Builder
"""

# First party imports (Horilla)
from horilla.utils.translation import gettext_lazy as _

__version__ = "1.11.20"
__module_name__ = "Process Builder"
__release_date__ = ""
__description__ = _(
    "Module for managing the process, including approval processes and review processes."
)
__icon__ = "assets/icons/process-management.svg"

__1_11_20__ = _(
    "The number of approver rows read from an approval rule form is "
    "limited to 100, so a very large value can no longer hang the "
    "server. The messages after activating or deactivating approval "
    "and review processes follow the user's language."
)

__1_11_19__ = _(
    "Review Jobs has a Review Jobs tab and a Review History tab, and a "
    "job opens in a full page with a Details tab and a Decision "
    "Timeline tab, like the approval jobs. Approvers decide on a field "
    "from the page, and the owner corrects a rejected field and "
    "resubmits it, which sends it back to every approver with the "
    "previous value shown. The history lists an approved review once, "
    "and deleting a history row removes it for every approver. Review "
    "decisions are kept in the ReviewDecision ledger: each approval, "
    "rejection, edit and resubmission is written when it happens, the "
    "timeline is read from it without rebuilding anything, a decision "
    "an edit made obsolete stays in the timeline, and two approvers "
    "saving together no longer overwrite each other. An invalid "
    "approval process id, and a negative review process id, show an "
    "error instead of a server error. A record owner who holds the view "
    "own Review Job permission sees the reviews of the records they own "
    "in Review Jobs and Review History, each review once and not when "
    "they are one of its approvers, and a review job names the owner of "
    "its record as its owner so the own permissions apply. Resubmitting "
    "a rejected field needs the change own permission for an owner (an "
    "approver or a user with the change permission still can), so view "
    "own only lets an owner look. Review Jobs gets bulk select, and an "
    "owner or user chip in a field value no longer shows blank lines. "
    "Upgrade: roles whose users resubmit only because they own the "
    "record need the change own Review Job permission, and reviews "
    "migrations 0006 and 0007 move the decisions out of additional_info "
    "and cannot be reversed, so back up the database first."
)

__1_11_18__ = _(
    "Pending Approvals and Pending Reviews tables appear on the home "
    "dashboard with Respond and Review actions, and approvals waiting for "
    "the user are offered to every user. The pending record filters are "
    "public so dashboard counts match the lists. The approval Record column"
    " is labelled Record, and Review uses its own icon. Date conditions "
    "support Not Equals, and status pills use the shared badge."
)

__1_11_17__ = _(
    "The Approval Instance and Review Job permissions open approval and "
    "review jobs, not only the approvers and the requester. Approval rules "
    "follow the approval process permissions and show Is Active read-only "
    "instead of hiding the column. Review rules and the review process "
    "controls check the right permissions. The approval process and rule "
    "forms have help icons, rule approvers are checked on save, and "
    "summaries show names instead of ids. Requested By is labelled on "
    "approval instances. The review process form lays out its condition "
    "rows and toggles and uses the shared error box."
)

__1_11_16__ = _(
    "Approval and review lists use the field-aware search, and list search "
    "covers their fields."
)

__1_11_15__ = _(
    "Approval and review condition pickers offer a user's department, role "
    "and company, and share the audit-field list."
)

__1_11_14__ = _(
    "Let a pending approver use Edit Details without the change permission. "
    "Show readable condition values on approval and review details."
)

__1_11_13__ = _(
    "Respect the approval edit policy in Edit Details and keep the approval "
    "detail page and sidebar after a reload."
)

__1_11_12__ = _(
    "Evaluate custom fields in approval and review conditions and show their "
    "labels on rule details."
)

__1_11_11__ = _(
    "Block the detail view while a record is pending approval; wire Record owner "
    "approver matching; add Create/Edit triggers on review processes."
)

__1_11_10__ = _(
    "Hide review jobs not assigned to the current user; add settings nav "
    "descriptions for Review and Approval Processes."
)

__1_11_9__ = _(
    "Replace list-view monkey patches with MixinExtension for approvals and "
    "reviews. Wire pending-approval guards into the bulk Edit Details save flow."
)

__1_11_8__ = _("Correct the stage value in Opportunity Field Review seed data.")

__1_11_7__ = _(
    "Use the shared is_active toggle column partial for approvals and reviews. Derive "
    "list/detail column labels from model verbose_name; add missing verbose_name on "
    "approval fields; stop forcing labels to title case; indexes on frequently filtered "
    "fields."
)

__1_11_6__ = _(
    "Apply runtime viewport fit on approval/review process lists and approval job/"
    "history detail screens."
)

__1_11_5__ = _(
    "Reviews: cap review process form modal body height with max-h so short forms no "
    "longer reserve a fixed 500px empty area."
)

__1_11_4__ = _(
    "Approvals: scope delegation to ApprovalInstance.delegated_approver instead of mutating "
    "shared process rules; replace alert()-based responses with messages.error and HTMX "
    "reload; register ApprovalInstance for export_data. Wrap approval form placeholders "
    "with gettext_lazy."
)

__1_11_3__ = _(
    "Re-raise HttpNotFound with exception chaining in process detail views to "
    "preserve context."
)

__1_11_2__ = _(
    "Approvals: fixed type mismatch when excluding pending approval objects from list "
    "view; added job detail body template and adjusted tab container height."
)

__1_11_1__ = _(
    'ApprovalRuleForm refactored to fields="__all__" with field_order, dropping the '
    "unused process_config field and the redundant view fields list. Fixed a KeyError on "
    "review-process create by adding keep_on_form for is_active. Migrated signal imports "
    "to the db.models.signals shim and added docstrings for pylint compliance."
)

__1_10_0__ = _(
    "Release 1.10: Process Builder consolidated under contrib.process with approvals "
    "and reviews sub-apps. Django app labels for approvals and reviews are unchanged; "
    "import paths and includes now use the contrib package layout."
)

__1_1_0__ = _(
    "Enhanced approval workflow with delete support in approval history, "
    "standard HTMX modal delete flow, and inline edit enforcement for "
    "pending/rejected records. Improved approval signals cleanup, "
    "review process table viewport handling, and redirect behavior."
)

__1_0_0__ = _(
    "Introduced unified Process Builder combining reviews and approvals "
    "into a flexible, condition-driven workflow engine with configurable "
    "approvers, field-level controls, and per-app process configuration."
)
