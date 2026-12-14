from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from budget.models import (
    Account,
    Budget,
    BudgetTransfer,
    Category,
    Period,
    PeriodScheme,
)


class AddBudgetTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.url = reverse("budget-manager")

        user = get_user_model().objects.create_user(
            username="add-budget-test",
            is_staff=True,
        )
        self.client.force_login(user)

        self.scheme = PeriodScheme.objects.create(
            name="Add Budget Test",
            scheme_type="MONTHLY",
            monthly_interval=1,
            start_date=self.today - timedelta(days=120),
            end_date=self.today + timedelta(days=150),
        )
        self.period = Period.objects.create(
            scheme=self.scheme,
            sequence=1,
            label="Current test period",
            start_date=self.today - timedelta(days=31),
            end_date=self.today + timedelta(days=60),
        )
        self.category = Category.objects.create(
            name="Add Budget Groceries",
            full_path="Add Budget Groceries",
            level=0,
        )

    def _open(self, period=None):
        period = period or self.period

        return self.client.get(
            self.url,
            {
                "respond_to": "new_budget",
                "scheme": self.scheme.pk,
                "period": period.pk,
            },
        )

    def _payload(self, **changes):
        data = {
            "action": "create",
            "budget_entry": "new",
            "manager_budget_id": "0",
            "manager_period_id": str(self.period.pk),
            "manager_category_id": "",
            "scheme": str(self.scheme.pk),
            "period": str(self.period.pk),
            "selected_date": self.period.end_date.isoformat(),
            "category": str(self.category.pk),
            "account": "",
            "amount": "-25.00",
            "type": "P",
            "due_date": self.today.isoformat(),
            "notes": "Created without an existing row",
        }
        data.update(changes)
        return data

    def test_blank_form_opens_without_any_budget_rows(self):
        response = self._open()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_new_budget"])

        form = response.context["budget_form"]
        self.assertFalse(form.is_bound)

        for name in ("category", "account", "amount", "notes"):
            self.assertIn(form[name].value(), (None, ""))

        self.assertEqual(form["type"].value(), "P")
        self.assertEqual(form["due_date"].value(), self.today)

        self.assertContains(response, 'name="budget_entry"')
        self.assertContains(response, 'value="new"')
        self.assertContains(response, 'value="create"')
        self.assertNotContains(response, 'value="update"')
        self.assertNotContains(response, 'value="delete"')
        self.assertEqual(Budget.objects.count(), 0)

    def test_other_periods_default_to_period_start(self):
        periods = [
            Period.objects.create(
                scheme=self.scheme,
                sequence=2,
                label="Past test period",
                start_date=self.today - timedelta(days=90),
                end_date=self.today - timedelta(days=60),
            ),
            Period.objects.create(
                scheme=self.scheme,
                sequence=3,
                label="Future test period",
                start_date=self.today + timedelta(days=90),
                end_date=self.today + timedelta(days=120),
            ),
        ]

        for period in periods:
            with self.subTest(period=period.label):
                response = self._open(period)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.context["budget_form"]["due_date"].value(),
                    period.start_date,
                )

    def test_invalid_entry_keeps_new_form_and_entered_values(self):
        response = self.client.post(
            self.url,
            self._payload(
                amount="",
                notes="Keep these notes after validation",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("HX-Redirect", response.headers)
        self.assertTrue(response.context["is_new_budget"])

        form = response.context["budget_form"]
        self.assertTrue(form.is_bound)
        self.assertIn("amount", form.errors)
        self.assertEqual(
            form["notes"].value(),
            "Keep these notes after validation",
        )

        self.assertContains(response, 'name="budget_entry"')
        self.assertEqual(Budget.objects.count(), 0)

    def test_create_ordinary_budget_without_existing_row(self):
        response = self.client.post(
            self.url,
            self._payload(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("HX-Redirect", response.headers)

        budget = Budget.objects.get()

        self.assertEqual(budget.category_id, self.category.pk)
        self.assertIsNone(budget.account_id)
        self.assertEqual(budget.amount, Decimal("-25.00"))
        self.assertEqual(budget.due_date, self.today)
        self.assertEqual(budget.type, "P")
        self.assertEqual(BudgetTransfer.objects.count(), 0)

        query = parse_qs(
            urlsplit(response.headers["HX-Redirect"]).query
        )
        self.assertEqual(
            query["saved_budget_id"],
            [str(budget.pk)],
        )

    def test_backdated_entry_waits_for_confirmation(self):
        yesterday = self.today - timedelta(days=1)
        data = self._payload(due_date=yesterday.isoformat())

        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("HX-Redirect", response.headers)
        self.assertTrue(response.context["is_new_budget"])
        self.assertTrue(response.context["backdate_warning"])
        self.assertContains(response, "Save Anyway")
        self.assertContains(response, 'name="budget_entry"')
        self.assertEqual(Budget.objects.count(), 0)

        confirmed = self.client.post(
            self.url,
            {
                **data,
                "confirmed_backdate": yesterday.isoformat(),
            },
        )

        self.assertIn("HX-Redirect", confirmed.headers)
        self.assertEqual(
            Budget.objects.get().due_date,
            yesterday,
        )

    def test_new_form_rejects_update_and_delete_actions(self):
        for action in ("update", "delete"):
            with self.subTest(action=action):
                response = self.client.post(
                    self.url,
                    self._payload(action=action),
                )

                self.assertEqual(response.status_code, 400)
                self.assertEqual(Budget.objects.count(), 0)
                self.assertEqual(BudgetTransfer.objects.count(), 0)

    def test_new_form_can_create_linked_transfer(self):
        checking = Account.objects.create(
            name="Add Test Checking",
            short_name="A",
            type="Checking",
            opening_balance=Decimal("0.00"),
        )
        savings = Account.objects.create(
            name="Add Test Savings",
            short_name="B",
            type="Saving",
            opening_balance=Decimal("0.00"),
        )

        checking_category = Category.objects.create(
            name="[Add Test Checking]",
            full_path="[Add Test Checking]",
            level=0,
        )
        savings_category = Category.objects.create(
            name="[Add Test Savings]",
            full_path="[Add Test Savings]",
            level=0,
        )

        response = self.client.post(
            self.url,
            self._payload(
                account=str(checking.pk),
                category=str(savings_category.pk),
                amount="-100.00",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("HX-Redirect", response.headers)
        self.assertEqual(Budget.objects.count(), 2)

        transfer = BudgetTransfer.objects.get()
        withdrawal = Budget.objects.get(pk=transfer.withdrawal_id)
        deposit = Budget.objects.get(pk=transfer.deposit_id)

        self.assertEqual(withdrawal.account_id, checking.pk)
        self.assertEqual(withdrawal.category_id, savings_category.pk)
        self.assertEqual(withdrawal.amount, Decimal("-100.00"))

        self.assertEqual(deposit.account_id, savings.pk)
        self.assertEqual(deposit.category_id, checking_category.pk)
        self.assertEqual(deposit.amount, Decimal("100.00"))
        self.assertEqual(withdrawal.due_date, deposit.due_date)
