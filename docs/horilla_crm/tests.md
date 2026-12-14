# Tests of the CRM apps (`horilla_crm/<app>/tests/`)

Since `3cda0afaf` (v1.20.0) every CRM app keeps its tests in a **`tests/` package** next to the app code, as `leads` and `core` already did. The reason is to keep models, views and forms separate from tests, so the test runner and pylint find the files in one place.

```
horilla_crm/accounts/tests/       __init__.py  test_tour.py  tests.py
horilla_crm/campaigns/tests/      __init__.py  test_tour.py  tests.py
horilla_crm/contacts/tests/       __init__.py  test_tour.py  tests.py
horilla_crm/forecast/tests/       __init__.py  test_tour.py  tests.py
horilla_crm/opportunities/tests/  __init__.py  test_form_layouts.py  test_onboarding.py  test_tour.py  tests.py
horilla_crm/leads/tests/          __init__.py  support.py  tests.py  test_*.py (see below)
```

- `__init__.py` is empty. Django discovers the `test*.py` modules; do not re-export them from `__init__`.
- Each module kept its name, so a test is addressed as, for example, `horilla_crm.opportunities.tests.test_onboarding`. Files were moved with their git history (renames).
- Moving broke two things that depended on the old location, both fixed: the **campaign** fixture test (`CampaignDemoDataTests`) read `load_data/campaign.json` from the folder of the test file and now looks **one folder up**; and in the calendar and dashboard apps relative imports (`from .models`) became absolute (`horilla.contrib.dashboard.models`). The other CRM apps had no relative imports or paths from their own location. Code that opens files next to a test must now go one level up.
- `scoring_rules` has no tests package.

```bash
python manage.py test horilla_crm.forecast.tests
python manage.py test horilla_crm.opportunities.tests.test_onboarding
python manage.py test horilla_crm.leads.tests
```

## Leads (`horilla_crm/leads/tests/`)

| Module | Covers |
|--------|--------|
| `tests.py` | Web-to-lead parsing, RTL and duplicate submission, feature registration, field requirements |
| `test_form_layouts.py` | Form-layout opt-in and Lead create/edit/duplicate |
| `test_history_rtl.py` | History tab RTL / Shamsi overlays |
| `test_assignment_rule_timing.py` | Custom-field assignment on create, with `on_commit` run when the server would run it |
| `test_assignment_on_forms.py` | "Assign using rules" on the create forms ([assignment_rule.md](leads/assignment_rule.md)) |
| `test_assignment_unavailability.py` | Assignment skips people who are unavailable |
| `test_owner_reassignment.py` | "Allow Owner Reassignment" on assignment rules |
| `test_conversion_hooks.py`, `test_convert_permission.py`, `test_converted_lead_history.py` | Lead conversion steps, permissions and history |
| `test_custom_date_fields.py`, `test_state_field_label.py`, `test_lead_display_name.py` | Custom date fields, the state subdivision label, the display name hook |
| `test_activity_related_to.py`, `test_mobile.py`, `test_onboarding.py`, `test_tour.py` | Activity "Related To", phone mode, onboarding steps, tours |
| `support.py` | `autocommit_on_commit()` / `AutocommitOnCommitMixin` (below) |

### `support.py`: `on_commit` timing in a `TestCase`

The assignment-rule engine runs from `Lead`'s `post_save` signal through `transaction.on_commit()`. A `TestCase` wraps each test in a transaction it rolls back, so Django never runs those callbacks. `captureOnCommitCallbacks(execute=True)` runs them only when its block ends, later than the server would, which makes the engine read a lead whose custom field values `form.save_m2m()` has not written yet.

`autocommit_on_commit(using=DEFAULT_DB_ALIAS)` (a context manager) gives a `TestCase` the server's moment (requests run in autocommit, `ATOMIC_REQUESTS` is off):

- Atomic blocks already open when it starts belong to the `TestCase` (`test_depth = len(connection.atomic_blocks)`).
- A callback registered **outside** any block the code under test opened runs **at once**.
- A callback registered **inside** such a block is held and runs when the outermost of those blocks exits without error; if the block rolls back, the callback is dropped with it.
- It patches `connection.on_commit` and `transaction.Atomic.__exit__` for the duration of the block, and logs an error (instead of raising) for a callback registered as `robust`.

`AutocommitOnCommitMixin.setUp()` enters it with `self.enterContext(...)`, so every test of the class gets it. Tests that save leads use the mixin instead of `TransactionTestCase`, which empties every table and re-runs the post-migrate seeding after each test (slow). `tests/test_assignment_rule_timing.py` fails when both `transaction.atomic` layers described in [assignment_rule.md](leads/assignment_rule.md) are removed.

Since `b4fe64f9e` (merge of public PR 123) the lead tests also carry pylint warning fixes (for example added test docstrings) across `test_activity_related_to.py`, `test_assignment_on_forms.py`, `test_assignment_unavailability.py`, `test_converted_lead_history.py`, `test_custom_date_fields.py`, `test_form_layouts.py`, `test_lead_display_name.py`, `test_mobile.py`, `test_onboarding.py`, `test_owner_reassignment.py` and `tests.py`. The diff of that commit is only in tests and `docs/horilla_crm/leads/assignment_rule.md`; no lead model, view or signal code changed in it.

## Forecast (`horilla_crm/forecast/tests/`)

`tests.py` builds a role hierarchy fixture (`HierarchyFixture`) and covers: forecast scope (`ForecastScopeTests`), the navbar view, target scope and whole-role targets, the target form render, the role tree and roll-ups, "include roles below" and the dashboard cards (`ForecastDashboardCardsTests`). `f314ab076` added two cases to the dashboard card class: that the home links filter only by what the card counts (Tasks Today, Meetings Today and Events Today use the `today` operator; Best Case Deals has no stage filter), and that the My Dashboard task cards link to every owner field of `Activity.OWNER_FIELDS`. `test_tour.py` has the tour ownership and lit-together tests.

The forecast table redesign (`263d0c53f`) shipped without new tests in that commit.

## Related documentation

- [Lead assignment rules](leads/assignment_rule.md)
- [Forecast type tab](forecast/forecast_type_tab.md)
- [Dashboard registrations](dashboard_registration.md)
