"""
Tests for the AND/OR conditions of dashboard components: how ``apply_component_conditions``
joins them, and that the drill-down URL carries the same conditions.
"""

# Standard library imports
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

# Third-party imports (Django)
from django.contrib.auth import get_user_model
from django.test import TestCase

# First party imports (Horilla)
from horilla.contrib.core.models import Company
from horilla.contrib.dashboard.utils import (
    apply_component_conditions,
    component_filter_url,
)
from horilla.utils import timezone


def condition(field, operator, value, logical_operator="and"):
    """A stand-in for a ``ComponentCriteria`` row."""
    return SimpleNamespace(
        field=field,
        operator=operator,
        value=value,
        logical_operator=logical_operator,
    )


class ApplyConditionsLogicTests(TestCase):
    """``apply_component_conditions`` joins conditions left to right by ``logical_operator``."""

    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        for username, first_name in (
            ("alice", "Anna"),
            ("bob", "Ben"),
            ("carol", "Anna"),
            ("dave", "Dan"),
        ):
            user_model.objects.create(
                username=username,
                email=f"{username}@example.com",
                first_name=first_name,
            )
        cls.users = user_model.objects.all()

    def usernames(self, conditions):
        """Usernames left after the conditions."""
        return sorted(
            apply_component_conditions(self.users, conditions).values_list(
                "username", flat=True
            )
        )

    def test_no_conditions_keeps_everything(self):
        """Nothing to apply leaves the queryset alone."""
        self.assertEqual(self.usernames([]), ["alice", "bob", "carol", "dave"])

    def test_and_conditions(self):
        """All-AND conditions narrow the queryset."""
        self.assertEqual(
            self.usernames(
                [
                    condition("first_name", "exact", "Anna"),
                    condition("username", "exact", "carol"),
                ]
            ),
            ["carol"],
        )

    def test_or_condition(self):
        """An OR condition widens the match."""
        self.assertEqual(
            self.usernames(
                [
                    condition("username", "exact", "bob"),
                    condition("username", "exact", "dave", "or"),
                ]
            ),
            ["bob", "dave"],
        )

    def test_conditions_join_left_to_right(self):
        """``a OR b AND c`` is ``(a OR b) AND c``, as on the list page."""
        self.assertEqual(
            self.usernames(
                [
                    condition("username", "exact", "alice"),
                    condition("username", "exact", "bob", "or"),
                    condition("first_name", "exact", "Anna", "and"),
                ]
            ),
            ["alice"],
        )

    def test_first_condition_logical_operator_is_ignored(self):
        """The first row has nothing before it to join."""
        self.assertEqual(
            self.usernames(
                [
                    condition("username", "exact", "bob", "or"),
                    condition("username", "exact", "dave", "or"),
                ]
            ),
            ["bob", "dave"],
        )

    def test_skipped_condition_does_not_take_part(self):
        """A condition with no value is skipped, with its logical operator."""
        self.assertEqual(
            self.usernames(
                [
                    condition("username", "exact", "bob"),
                    condition("username", "exact", "", "or"),
                ]
            ),
            ["bob"],
        )

    def test_unknown_field_is_skipped(self):
        """A field that does not exist is left out instead of breaking the chart."""
        self.assertEqual(
            self.usernames(
                [
                    condition("not_a_field", "exact", "x"),
                    condition("username", "exact", "bob", "or"),
                ]
            ),
            ["bob"],
        )


class SpecialConditionTests(TestCase):
    """The conditions the form offers beyond equals/contains: dates, ranges, several values."""

    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.company_a = Company.objects.create(name="A Co")
        cls.company_b = Company.objects.create(name="B Co")
        cls.company_c = Company.objects.create(name="C Co")
        for username, company in (
            ("alice", cls.company_a),
            ("bob", cls.company_b),
            ("carol", cls.company_c),
        ):
            user_model.objects.create(
                username=username, email=f"{username}@example.com", company=company
            )
        cls.users = user_model.objects.all()

    def usernames(self, conditions):
        """Usernames left after the conditions."""
        return sorted(
            apply_component_conditions(self.users, conditions).values_list(
                "username", flat=True
            )
        )

    def test_relative_date_operator(self):
        """ "This month" matches what was created now, with no value typed."""
        self.assertEqual(
            self.usernames([condition("date_joined", "this_month", "")]),
            ["alice", "bob", "carol"],
        )

    def test_relative_date_operator_with_or(self):
        """A relative date joins an OR like any other condition."""
        self.assertEqual(
            self.usernames(
                [
                    condition("username", "exact", "alice"),
                    condition("date_joined", "yesterday", "", "or"),
                ]
            ),
            ["alice"],
        )

    def test_between_dates(self):
        """Between reads the "start,end" value the form saves."""
        self.assertEqual(
            self.usernames(
                [condition("date_joined", "between", "2000-01-01,2100-01-01")]
            ),
            ["alice", "bob", "carol"],
        )
        self.assertEqual(
            self.usernames(
                [condition("date_joined", "between", "2000-01-01,2000-01-02")]
            ),
            [],
        )

    def test_equals_with_several_values(self):
        """Owner = A or B (a multi-select) matches either, not neither."""
        value = f"{self.company_a.pk},{self.company_c.pk}"
        self.assertEqual(
            self.usernames([condition("company", "exact", value)]), ["alice", "carol"]
        )


class ComponentFilterUrlTests(TestCase):
    """The drill-down URL carries the component's conditions."""

    section_info = {"section": "leads", "url": "/leads/"}

    def params(self, url):
        """Query string of ``url`` as a dict of lists."""
        return parse_qs(urlparse(url).query)

    def test_without_conditions_only_the_section(self):
        """No conditions and no slice: a plain list link."""
        self.assertEqual(
            component_filter_url(self.section_info, []), "/leads/?section=leads"
        )

    def test_and_conditions_carry_no_logic(self):
        """All-AND URLs stay as they were, with no ``logic`` parameter."""
        params = self.params(
            component_filter_url(
                self.section_info,
                [condition("status", "exact", "new")],
                [("lead_source", "exact", 3)],
            )
        )
        self.assertEqual(params["field"], ["status", "lead_source"])
        self.assertEqual(params["value"], ["new", "3"])
        self.assertNotIn("logic", params)

    def test_or_conditions_carry_logic(self):
        """An OR condition is sent, and the slice joins the whole group with AND."""
        params = self.params(
            component_filter_url(
                self.section_info,
                [
                    condition("status", "exact", "new"),
                    condition("status", "exact", "open", "or"),
                ],
                [("lead_source", "exact", 3)],
            )
        )
        self.assertEqual(params["field"], ["status", "status", "lead_source"])
        self.assertEqual(params["logic"], ["AND", "OR", "AND"])

    def test_relative_date_needs_no_value(self):
        """ "This month" has no value but still goes into the link."""
        params = self.params(
            component_filter_url(
                self.section_info, [condition("created_at", "this_month", "")]
            )
        )
        self.assertEqual(params["operator"], ["this_month"])

    def test_between_sends_start_and_end(self):
        """A date range goes as start and end values, matched to its row."""
        params = self.params(
            component_filter_url(
                self.section_info,
                [condition("created_at", "between", "2026-01-01,2026-01-31")],
            )
        )
        self.assertEqual(params["start_value"], ["2026-01-01"])
        self.assertEqual(params["end_value"], ["2026-01-31"])

    def test_empty_conditions_are_left_out(self):
        """A condition ``apply_component_conditions`` skips is not in the URL either."""
        params = self.params(
            component_filter_url(
                self.section_info,
                [
                    condition("status", "exact", "new"),
                    condition("source", "exact", "", "or"),
                ],
            )
        )
        self.assertEqual(params["field"], ["status"])
        self.assertNotIn("logic", params)


class WindowDateOperatorTests(TestCase):
    """The windows around today (Next 30 Days, In the Past...) as conditions."""

    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        # date_joined stands in for a record's date: 40 days ago ... 40 days ahead
        cls.today = timezone.localdate()
        for offset in (-40, -3, 0, 5, 20, 40):
            user = user_model.objects.create(
                username=f"d{offset}", email=f"d{offset}@example.com"
            )
            user_model.objects.filter(pk=user.pk).update(
                date_joined=timezone.now() + timedelta(days=offset)
            )

    def offsets(self, operator):
        """Day offsets of the users a condition on ``date_joined`` keeps."""
        users = apply_component_conditions(
            get_user_model().objects.all(), [condition("date_joined", operator, "")]
        )
        return sorted(
            int(name[1:]) for name in users.values_list("username", flat=True)
        )

    def test_windows_ahead(self):
        self.assertEqual(self.offsets("next_7_days"), [0, 5])
        self.assertEqual(self.offsets("next_30_days"), [0, 5, 20])

    def test_windows_behind(self):
        self.assertEqual(self.offsets("last_7_days"), [-3, 0])
        self.assertEqual(self.offsets("last_30_days"), [-3, 0])

    def test_last_six_months_is_this_month_and_the_five_before(self):
        from datetime import date

        from horilla.contrib.dashboard.utils import _window_bounds

        self.assertEqual(
            _window_bounds("last_6_months", date(2026, 12, 10)),
            (date(2026, 7, 1), date(2026, 12, 31)),
        )
        self.assertEqual(
            _window_bounds("last_6_months", date(2026, 3, 15)),
            (date(2025, 10, 1), date(2026, 3, 31)),
        )

    def test_open_ended_windows(self):
        self.assertEqual(self.offsets("in_the_past"), [-40, -3])
        self.assertEqual(self.offsets("until_next_7_days"), [-40, -3, 0, 5])
