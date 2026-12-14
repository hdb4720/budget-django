from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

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
    PeriodSummary,
)
from budget.budget.services.budget_transfer import (
    save_budget_with_transfer,
)


class TransferViewTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.future = self.today + timedelta(days=1)

        self.user = get_user_model().objects.create_user(
            username="transfer-view-test",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(self.user)
        self.url = reverse("budget-manager")

        self.scheme = PeriodScheme.objects.create(
            name="Transfer View Test",
            scheme_type="MONTHLY",
            monthly_interval=1,
            start_date=self.today - timedelta(days=31),
            end_date=self.today + timedelta(days=60),
        )
        self.period = Period.objects.create(
            scheme=self.scheme,
            sequence=1,
            label="Transfer test period",
            start_date=self.today - timedelta(days=31),
            end_date=self.today + timedelta(days=60),
        )

        self.account_a = Account.objects.create(
            name="View Checking",
            short_name="A",
            type="Checking",
            opening_date=self.period.start_date,
            opening_balance=Decimal("0.00"),
        )
        self.account_b = Account.objects.create(
            name="View Savings",
            short_name="B",
            type="Saving",
            opening_date=self.period.start_date,
            opening_balance=Decimal("0.00"),
        )

        self.category_a = Category.objects.create(
            name="[View Checking]",
            full_path="[View Checking]",
            level=0,
        )
        self.category_b = Category.objects.create(
            name="[View Savings]",
            full_path="[View Savings]",
            level=0,
        )
        self.ordinary_category = Category.objects.create(
            name="View Groceries",
            full_path="View Groceries",
            level=0,
        )

        self.seed = Budget.objects.create(
            account=self.account_a,
            category=self.ordinary_category,
            due_date=self.future,
            amount=Decimal("-25.00"),
            type="P",
            notes="Original budget",
        )

        # These tests concern the transfer interface, not
        # historical reports or the PeriodSummary database view.
        summaries = patch(
            "budget.budget.services.manager_context.build_summaries",
            return_value=PeriodSummary.objects.none(),
        )
        summaries.start()
        self.addCleanup(summaries.stop)

        session = self.client.session
        session["manager_sorting"] = {
            "sort_field": "category",
            "sort_direction": "desc",
        }
        session["manager_view"] = "budgets"
        session.save()

    def _pair(self, due_date=None):
        return save_budget_with_transfer(
            Budget(
                account=self.account_a,
                category=self.category_b,
                due_date=due_date or self.future,
                amount=Decimal("-100.00"),
                type="P",
                notes="Linked transfer",
            )
        )

    def _payload(self, budget, action="update", **changes):
        data = {
            "action": action,
            "manager_budget_id": str(budget.pk),
            "manager_period_id": str(self.period.pk),
            "manager_category_id": str(budget.category_id),
            "scheme": str(self.scheme.pk),
            "period": str(self.period.pk),
            "selected_date": self.period.end_date.isoformat(),
            "category": str(budget.category_id),
            "account": (
                str(budget.account_id)
                if budget.account_id is not None
                else ""
            ),
            "type": budget.type,
            "amount": str(budget.amount),
            "due_date": budget.due_date.isoformat(),
            "notes": budget.notes or "",
        }
        data.update(changes)
        return data

    def _assert_redirect(self, response, saved_budget_id=None):
        self.assertEqual(response.status_code, 200)
        self.assertIn("HX-Redirect", response.headers)

        parts = urlsplit(response.headers["HX-Redirect"])
        query = parse_qs(parts.query)

        self.assertEqual(parts.path, self.url)
        self.assertEqual(query["scheme"], [str(self.scheme.pk)])
        self.assertEqual(query["period"], [str(self.period.pk)])
        self.assertEqual(query["sort_field"], ["category"])
        self.assertEqual(query["sort_direction"], ["desc"])
        self.assertEqual(query["restore_row"], ["1"])

        if saved_budget_id is not None:
            self.assertEqual(
                query["saved_budget_id"],
                [str(saved_budget_id)],
            )

    def _snapshot(self):
        return {
            "budgets": list(
                Budget.objects.order_by("pk").values()
            ),
            "transfers": list(
                BudgetTransfer.objects.order_by("pk").values()
            ),
        }

    def test_create_from_existing_row_creates_separate_pair(self):
        original = Budget.objects.filter(
            pk=self.seed.pk
        ).values().get()

        response = self.client.post(
            self.url,
            self._payload(
                self.seed,
                action="create",
                category=str(self.category_b.pk),
                amount="-100.00",
            ),
        )

        transfer = BudgetTransfer.objects.get()
        self._assert_redirect(
            response,
            transfer.withdrawal_id,
        )

        self.assertEqual(Budget.objects.count(), 3)
        self.assertEqual(
            Budget.objects.filter(pk=self.seed.pk).values().get(),
            original,
        )
        self.assertEqual(
            Budget.objects.get(pk=transfer.withdrawal_id).amount,
            Decimal("-100.00"),
        )
        self.assertEqual(
            Budget.objects.get(pk=transfer.deposit_id).amount,
            Decimal("100.00"),
        )

    def test_update_deposit_updates_partner_and_return_target(self):
        _, transfer = self._pair()
        deposit = Budget.objects.get(pk=transfer.deposit_id)
        new_date = self.future + timedelta(days=2)

        response = self.client.post(
            self.url,
            self._payload(
                deposit,
                amount="175.00",
                due_date=new_date.isoformat(),
                notes="Updated through Manager",
            ),
        )

        self._assert_redirect(response, deposit.pk)

        withdrawal = Budget.objects.get(pk=transfer.withdrawal_id)
        deposit.refresh_from_db()

        self.assertEqual(withdrawal.amount, Decimal("-175.00"))
        self.assertEqual(deposit.amount, Decimal("175.00"))
        self.assertEqual(withdrawal.due_date, new_date)
        self.assertEqual(deposit.due_date, new_date)
        self.assertEqual(
            withdrawal.notes,
            "Updated through Manager",
        )
        self.assertEqual(withdrawal.notes, deposit.notes)
        self.assertEqual(Budget.objects.count(), 3)

    def test_selection_modal_identifies_linked_pair(self):
        saved, transfer = self._pair()

        response = self.client.get(
            self.url,
            {
                "respond_to": "selection",
                "scheme": self.scheme.pk,
                "period": self.period.pk,
                "manager_period_id": self.period.pk,
                "manager_category_id": saved.category_id,
                "manager_budget_id": saved.pk,
            },
        )

        self.assertContains(
            response,
            f"Linked transfer {transfer.pk}",
        )
        self.assertContains(response, "Update Transfer")
        self.assertContains(response, "Delete Transfer")
        self.assertContains(
            response,
            f"Delete BOTH transfer budgets "
            f"{transfer.withdrawal_id} and {transfer.deposit_id}?",
        )

    def test_same_account_error_is_displayed_without_saving(self):
        before = self._snapshot()

        response = self.client.post(
            self.url,
            self._payload(
                self.seed,
                action="create",
                category=str(self.category_a.pk),
                amount="-100.00",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("HX-Redirect", response.headers)
        self.assertContains(response, "two different accounts")
        self.assertTrue(
            response.context["budget_form"].non_field_errors()
        )
        self.assertEqual(self._snapshot(), before)

    def test_backdated_create_waits_for_confirmation(self):
        yesterday = self.today - timedelta(days=1)

        data = self._payload(
            self.seed,
            action="create",
            category=str(self.category_b.pk),
            amount="-100.00",
            due_date=yesterday.isoformat(),
        )
        before = self._snapshot()

        warning = self.client.post(self.url, data)

        self.assertEqual(warning.status_code, 200)
        self.assertNotIn("HX-Redirect", warning.headers)
        self.assertTrue(warning.context["backdate_warning"])
        self.assertContains(warning, "Save Anyway")
        self.assertEqual(self._snapshot(), before)

        confirmed = self.client.post(
            self.url,
            {
                **data,
                "confirmed_backdate": yesterday.isoformat(),
            },
        )

        transfer = BudgetTransfer.objects.get()
        self._assert_redirect(
            confirmed,
            transfer.withdrawal_id,
        )

        self.assertEqual(
            Budget.objects.get(pk=transfer.withdrawal_id).due_date,
            yesterday,
        )
        self.assertEqual(
            Budget.objects.get(pk=transfer.deposit_id).due_date,
            yesterday,
        )

    def test_unchanged_past_date_does_not_warn_again(self):
        yesterday = self.today - timedelta(days=1)
        saved, transfer = self._pair(due_date=yesterday)

        response = self.client.post(
            self.url,
            self._payload(saved, amount="-120.00"),
        )

        self._assert_redirect(response, saved.pk)

        self.assertEqual(
            Budget.objects.get(pk=transfer.withdrawal_id).amount,
            Decimal("-120.00"),
        )
        self.assertEqual(
            Budget.objects.get(pk=transfer.deposit_id).amount,
            Decimal("120.00"),
        )

    def test_delete_either_side_removes_pair_and_keeps_seed(self):
        for role in ("withdrawal_id", "deposit_id"):
            with self.subTest(role=role):
                _, transfer = self._pair()
                selected = Budget.objects.get(
                    pk=getattr(transfer, role)
                )

                response = self.client.post(
                    self.url,
                    self._payload(selected, action="delete"),
                )

                self._assert_redirect(response)
                self.assertEqual(BudgetTransfer.objects.count(), 0)
                self.assertEqual(
                    list(Budget.objects.values_list("pk", flat=True)),
                    [self.seed.pk],
                )

    def test_unlinked_transfer_update_shows_error(self):
        manual = Budget(
            account=self.account_a,
            category=self.category_b,
            due_date=self.future,
            amount=Decimal("-100.00"),
            type="P",
            notes="Manual unlinked transfer",
        )
        manual.save()
        before = self._snapshot()

        response = self.client.post(
            self.url,
            self._payload(manual, amount="-150.00"),
        )

        self.assertContains(
            response,
            "must be linked",
        )
        self.assertNotIn("HX-Redirect", response.headers)
        self.assertEqual(self._snapshot(), before)

    def test_budget_admin_is_read_only_even_for_superuser(self):
        _, transfer = self._pair()
        selected_id = transfer.withdrawal_id
        before = self._snapshot()

        change_url = reverse(
            "admin:budget_budget_change",
            args=[selected_id],
        )

        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="_save"')

        self.assertEqual(
            self.client.get(
                reverse("admin:budget_budget_add")
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                change_url,
                {"amount": "-999.00"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse(
                    "admin:budget_budget_delete",
                    args=[selected_id],
                ),
                {"post": "yes"},
            ).status_code,
            403,
        )

        # The former bulk-delete action must not remove anything.
        self.client.post(
            reverse("admin:budget_budget_changelist"),
            {
                "action": "delete_selected",
                "_selected_action": [str(selected_id)],
            },
        )

        self.assertEqual(self._snapshot(), before)

    def test_anonymous_post_cannot_change_transfer(self):
        saved, _ = self._pair()
        before = self._snapshot()
        self.client.logout()

        response = self.client.post(
            self.url,
            self._payload(saved, amount="-999.00"),
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.headers["Location"])
        self.assertEqual(self._snapshot(), before)
