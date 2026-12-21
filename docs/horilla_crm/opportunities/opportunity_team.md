# Opportunity Teams — Team Selling (`horilla_crm.opportunities.views.opportunity_team`)

## What this module does

Provides the **Team Selling** feature for opportunities: create named teams, assign default members with roles and access levels, then attach teams or individual members to individual opportunities.

---

## Feature flag: `TeamSellingRequiredMixin`

All team-selling views inherit this mixin. It gates access behind a runtime feature flag:

```python
class TeamSellingRequiredMixin:
    def dispatch(self, request, *args, **kwargs):
        if not team_selling_is_enabled():
            if request.headers.get("HX-Request"):
                response = HttpResponse(status=204)
                response["HX-Redirect"] = reverse("opportunities:team_selling_setup")
                return response
            return HttpResponseForbidden()
        return super().dispatch(request, *args, **kwargs)
```

- **HTMX requests** → 204 + `HX-Redirect` header pointing at the setup page.
- **Non-HTMX requests** → HTTP 403.

The setup page (`TeamSellingSetupView`) and `ToggleTeamSellingView` are exempt from this mixin so users can enable the feature.

Feature checks resolve through **`OpportunitySettings.is_team_selling_enabled`** (and related helpers), which load the company settings row via request-local cache then the [per-company settings cache](../../horilla/contrib/utils/company_settings_cache.md) (`CACHE_NAMESPACE = "opportunities.settings"`). Invalidate on `save` / `delete` / create.

---

## View inventory

### Team management

| View | Base | Purpose |
|------|------|---------|
| `OpportunityTeamView` | `HorillaView` | Main section shell — [My Settings list shell](../../horilla/contrib/core/settings_list_shell.md#my-settings-list-shell-my_settings_list_shellhtml) (`my_settings_list_shell.html`) |
| `OpportunityTeamNavbar` | `HorillaNavView` | Navigation with "Create Team" action |
| `OpportunityTeamListView` | `HorillaListView` | Owner-filtered list of teams |
| `OpportunityTeamFormView` | `HorillaSingleFormView` | Create/update team; condition rows for bulk member add |
| `OpportunityTeamDetailView` | `DetailView` | Team detail page |
| `OpportunityTeamDetailNavbar` | `HorillaNavView` | Detail page navigation |
| `OpportunityTeamDetailListView` | `HorillaListView` | List of default members for a team |
| `OpportunityTeamDeleteView` | `HorillaSingleDeleteView` | Delete team |

### Member management

| View | Base | Purpose |
|------|------|---------|
| `OpportunityTeamMemberCreateView` | `HorillaSingleFormView` | Add one or more default members via condition rows |
| `OpportunityTeamMemberUpdateView` | `HorillaSingleFormView` | Edit role/access level for a default member |
| `OpportunityTeamMembersDeleteView` | `HorillaSingleDeleteView` | Remove a default member from a team |

### Opportunity-level team assignment

| View | Base | Purpose |
|------|------|---------|
| `AddDefaultTeamView` | `HorillaSingleFormView` | Attach a named team (with its default members) to an opportunity |
| `AddOpportunityMemberView` | `HorillaSingleFormView` | Add individual members directly to an opportunity |
| `OpportunityMemberUpdateView` | `HorillaSingleFormView` | Update a member's role on an opportunity |
| `OpportunityMembersDeleteView` | `HorillaSingleDeleteView` | Remove a member; checks for `OpportunitySplit` before deletion |

### Feature control

| View | Base | Purpose |
|------|------|---------|
| `TeamSellingSetupView` | `TemplateView` | Onboarding / setup page shown when feature is disabled |
| `ToggleTeamSellingView` | `View` | Enable or disable the team selling feature flag |

---

## Key patterns

### Condition rows for bulk member creation

`OpportunityTeamMemberCreateView` sets `condition_fields = ["user", "team_role", "opportunity_access_level"]` with `condition_model = None`. Each non-empty condition row produces one `OpportunityTeamMember` instance. Duplicate detection checks the `(user, team)` pair within the same submit.

**Add Members is required.** The team, default-member and opportunity-member views set `condition_fields_required = True`, which makes the generic single form show a red `*` after the condition section title. `RequiredMemberRowsMixin` (on `OpportunityTeamMemberForm` and `OpportunityMemberForm`; the team form's own messages follow the same wording) checks each submitted row instead of letting the database fail:

- a row with some but not all required fields gives "<Field> is required for member row N." (rows are numbered by position in the list, not by internal id); fields with a default, such as the access level, are not required;
- a fully empty row is ignored; when every row is empty the form shows "Add at least one member.".

In the default team member and Add Opportunity Members modals, the **Team Member** select no longer lists users who are already in that team or on that opportunity.

### Who can use Team Selling

`OpportunitySettings` stores `team_selling_access_type` plus allowed roles and users: all users, specific roles, or specific users. `user_can_use_team_selling` is what `TeamSellingRequiredMixin` and the My Settings entry check, so a user outside that set does not see or open the team views. The setup page is a Team Selling card (toggle and status) and an Access Control card. The Opportunity Split enable toggle uses the same card.

Changing the access settings needs `opportunities.change_opportunitysettings` (`permission_required` on `_TeamSellingAccessFormView`, not the create-time add permission); the cards are greyed out for users without it. The role and user pickers use `TeamSellingAccessRolesForm` and `TeamSellingAccessUsersForm`, which answer the search endpoint (`get_select2_queryset`: roles, or active users, of the active company) for whoever holds that permission, so no view permission on roles or users is needed.

`OpportunitySplit.OWNER_FIELDS` is `["user"]`, so a user with only `view_own_opportunitysplit` sees their own splits in lists and reports.

### Ownership and permissions (Team Selling)

`OpportunityTeam`, `OpportunityTeamMember` and `OpportunitySplit` are `@permission_exempt_model`: they get no permissions of their own and are not listed in Roles and Permissions. Adding, editing and removing opportunity team members, adding a default team and managing splits (`opportunity_split/manage.py`) need change access on the opportunity (or superuser); `add_opportunitysplit` no longer grants it. The team member row actions in `detail_sections.py` use the opportunity's change permission and team access. Opportunity Split Settings follows `view_opportunitysettings` and `change_opportunitysettings`. Opportunity contact roles and team members decide edit and delete rights from the records they join (`is_change_granted`, `is_delete_granted`), since they have no owner field; the Edit and Delete actions on related rows of the account, contact and opportunity detail pages use the parent record's change permission.

Team-selling views do **not** require blanket `add_opportunityteammember` /
`change_opportunityteammember` (etc.) admin grants for day-to-day use:

- Any user can create, edit, and delete **their own** Opportunity Team and its
  default members (`OpportunityTeamFormView`, member create/update/delete, team
  delete) via ownership-aware `has_permission()` / `get_object()` overrides.
- On a specific opportunity, the owner (or anyone for whom
  `Opportunity.is_change_granted()` is true — role managers, Read/Write or
  Owner team access) can add a default team, add members, and update/remove
  members. Opportunity-level member views resolve access through the parent
  Opportunity because `OpportunityTeamMember` has no `OWNER_FIELDS` of its own.
- A team role works on its own. `TEAM_ACCESS_LEVELS_FOR_ACTION` maps the
  member's **Opportunity Access Level** to actions: Read Only views; Read/Write
  also edits; Owner also deletes (`delete` is `["owner"]` only). The
  `is_view_granted()`, `is_change_granted()` and `is_delete_granted()` hooks
  accept the team grant through the access level alone, so the member's own role
  needs no `*_own_opportunity` permission.
- The detail page, its tabs and related lists open for anyone `opportunity_view_required`
  (`opportunities/views/core/access.py`) lets in: `view_opportunity`,
  `view_own_opportunity`, or a team member whose access level allows viewing.
- The owner path of those hooks (`_is_owner_with_perm`) needs the matching
  `<action>_own_opportunity` permission, so a role holding only
  `view_own_opportunity` no longer passes the edit or delete checks.
  **Duplicate** needs add access (`is_add_granted()`: owner with
  `add_own_opportunity`).
- `OpportunityTeamListView` / `OpportunityTeamDetailListView` set
  `owner_filtration = False` and scope querysets themselves, so the generic
  view/view_own gate does not empty the list after a user creates their team.
- Related-list **Add Team** / **Add Members** buttons use the same
  `is_change_granted()` check so the UI matches who can submit those actions.

### Duplicate prevention

Both team-level and opportunity-level member views use `check_duplicate_instance` to prevent inserting the same user twice:

- Team members: unique on `(user, team)`.
- Opportunity members: unique on `(user, opportunity)`.

### OpportunitySplit guard on delete

`OpportunityMembersDeleteView.delete()` checks whether the member being removed has a linked `OpportunitySplit` row before proceeding. If a split exists, deletion is blocked and an error message is returned.

### URL param normalization

Some HTMX chains can produce malformed query strings (e.g. `?obj=3?obj=3`). Views that read an `obj` query param strip trailing `?…` fragments via `obj.split("?")[0].strip()` before using the value.

### Active company

`OpportunityTeamFormView` and `AddDefaultTeamView` fall back to `get_active_company()` (from `horilla.contrib.utils.middlewares`) when the company is not set on the form instance. It reads the thread-local request, which is the only available company reference during save.

---

## Related documentation

- [Opportunity stages](opportunity_stages.md)
- My Settings list shell: [../../horilla/contrib/core/settings_list_shell.md](../../horilla/contrib/core/settings_list_shell.md#my-settings-list-shell-my_settings_list_shellhtml)
- Empty-state partials (team-selling setup gate): [../../templates/components/empty_state.md](../../templates/components/empty_state.md)
- `HorillaSingleFormView` multi-instance example: [../../horilla/contrib/generics/views/single_form.md](../../horilla/contrib/generics/views/single_form.md)
- `HorillaListView`: [../../horilla/contrib/generics/views/list.md](../../horilla/contrib/generics/views/list.md)
- Four-layer permissions: [../../horilla/contrib/generics/mixins.md](../../horilla/contrib/generics/mixins.md)
