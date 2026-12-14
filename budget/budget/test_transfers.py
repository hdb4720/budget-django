from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase

from budget.models import Account, Budget, BudgetTransfer, Category
from budget.budget.services.budget_transfer import (
    delete_budget_with_transfer,
    link_existing_transfer,
    save_budget_with_transfer,
)


class BudgetTransferTests(TestCase):
    def setUp(self):
        self.account_a = Account.objects.create(
            name="Transfer Checking",
            short_name="A",
            type="Checking",
            opening_balance=Decimal("0.00"),
        )
        self.account_b = Account.objects.create(
            name="Transfer Savings",
            short_name="B",
            type="Saving",
            opening_balance=Decimal("0.00"),
        )

        self.category_a = Category.objects.create(
            name="[Transfer Checking]",
            full_path="[Transfer Checking]",
            level=0,
        )
        self.category_b = Category.objects.create(
            name="[Transfer Savings]",
            full_path="[Transfer Savings]",
            level=0,
        )
        self.ordinary_category = Category.objects.create(
            name="Groceries",
            full_path="Groceries",
            level=0,
        )

        self.day = date(2026, 12, 23)

    def _candidate(self, deposit=False):
        return Budget(
            account=self.account_b if deposit else self.account_a,
            category=self.category_a if deposit else self.category_b,
            amount=Decimal("100.00") if deposit else Decimal("-100.00"),
            due_date=self.day,
            type="P",
            notes="Transfer test",
        )

    def _create_pair(self):
        return save_budget_with_transfer(self._candidate())

    def _snapshot(self):
        return {
            "budgets": list(
                Budget.objects.order_by("pk").values()
            ),
            "transfers": list(
                BudgetTransfer.objects.order_by("pk").values()
            ),
        }

    def _assert_pair(self, transfer, amount="100.00"):
        withdrawal = Budget.objects.get(
            pk=transfer.withdrawal_id
        )
        deposit = Budget.objects.get(
            pk=transfer.deposit_id
        )

        self.assertEqual(withdrawal.account_id, self.account_a.pk)
        self.assertEqual(withdrawal.category_id, self.category_b.pk)
        self.assertEqual(deposit.account_id, self.account_b.pk)
        self.assertEqual(deposit.category_id, self.category_a.pk)
        self.assertEqual(withdrawal.amount, -Decimal(amount))
        self.assertEqual(deposit.amount, Decimal(amount))
        self.assertEqual(withdrawal.due_date, deposit.due_date)
        self.assertEqual(withdrawal.type, deposit.type)
        self.assertEqual(withdrawal.notes, deposit.notes)

    def test_ordinary_budget_create_update_delete(self):
        budget = Budget(
            category=self.ordinary_category,
            account=None,
            due_date=self.day,
            amount=Decimal("-25.00"),
            type="P",
            notes="Ordinary budget",
        )

        saved, transfer = save_budget_with_transfer(budget)
        saved_id = saved.pk

        self.assertIsNone(transfer)
        self.assertEqual(Budget.objects.count(), 1)
        self.assertEqual(BudgetTransfer.objects.count(), 0)

        saved.amount = Decimal("-30.00")
        updated, transfer = save_budget_with_transfer(saved)

        self.assertEqual(updated.pk, saved_id)
        self.assertIsNone(transfer)
        self.assertEqual(
            Budget.objects.get(pk=saved_id).amount,
            Decimal("-30.00"),
        )

        self.assertEqual(
            delete_budget_with_transfer(saved_id),
            (saved_id,),
        )
        self.assertEqual(Budget.objects.count(), 0)

    def test_create_from_withdrawal(self):
        saved, transfer = self._create_pair()

        self.assertEqual(saved.pk, transfer.withdrawal_id)
        self.assertEqual(Budget.objects.count(), 2)
        self.assertEqual(BudgetTransfer.objects.count(), 1)
        self._assert_pair(transfer)

    def test_create_from_deposit(self):
        saved, transfer = save_budget_with_transfer(
            self._candidate(deposit=True)
        )

        self.assertEqual(saved.pk, transfer.deposit_id)
        self.assertEqual(Budget.objects.count(), 2)
        self._assert_pair(transfer)

    def test_update_from_deposit_synchronizes_partner(self):
        _, transfer = self._create_pair()
        original_ids = {
            transfer.withdrawal_id,
            transfer.deposit_id,
        }

        deposit = Budget.objects.get(pk=transfer.deposit_id)
        deposit.amount = Decimal("175.00")
        deposit.due_date = date(2026, 12, 30)
        deposit.type = "T"
        deposit.notes = "Changed from deposit side"

        _, updated_transfer = save_budget_with_transfer(deposit)

        self.assertEqual(updated_transfer.pk, transfer.pk)
        self.assertEqual(
            {
                updated_transfer.withdrawal_id,
                updated_transfer.deposit_id,
            },
            original_ids,
        )
        self.assertEqual(Budget.objects.count(), 2)
        self._assert_pair(updated_transfer, "175.00")

        withdrawal = Budget.objects.get(
            pk=updated_transfer.withdrawal_id
        )
        self.assertEqual(withdrawal.due_date, date(2026, 12, 30))
        self.assertEqual(withdrawal.type, "T")
        self.assertEqual(withdrawal.notes, "Changed from deposit side")

    def test_sign_change_switches_roles_without_replacing_budgets(self):
        saved, transfer = self._create_pair()
        old_withdrawal_id = transfer.withdrawal_id
        old_deposit_id = transfer.deposit_id

        saved.amount = Decimal("40.00")
        _, updated_transfer = save_budget_with_transfer(saved)

        self.assertEqual(updated_transfer.pk, transfer.pk)
        self.assertEqual(updated_transfer.deposit_id, old_withdrawal_id)
        self.assertEqual(updated_transfer.withdrawal_id, old_deposit_id)
        self.assertEqual(Budget.objects.count(), 2)

        self.assertEqual(
            Budget.objects.get(pk=old_withdrawal_id).amount,
            Decimal("40.00"),
        )
        self.assertEqual(
            Budget.objects.get(pk=old_deposit_id).amount,
            Decimal("-40.00"),
        )

    def test_same_account_transfer_is_rejected(self):
        candidate = self._candidate()
        candidate.category = self.category_a

        with self.assertRaisesMessage(
            ValidationError,
            "two different accounts",
        ):
            save_budget_with_transfer(candidate)

        self.assertEqual(Budget.objects.count(), 0)
        self.assertEqual(BudgetTransfer.objects.count(), 0)

    def test_missing_reciprocal_category_is_rejected(self):
        self.category_a.delete()

        with self.assertRaisesMessage(
            ValidationError,
            "matching transfer category",
        ):
            save_budget_with_transfer(self._candidate())

        self.assertEqual(Budget.objects.count(), 0)
        self.assertEqual(BudgetTransfer.objects.count(), 0)

    def test_unlinked_transfer_cannot_be_updated_or_deleted(self):
        manual = self._candidate()
        manual.save()
        before = self._snapshot()

        manual.amount = Decimal("-120.00")

        with self.assertRaises(ValidationError):
            save_budget_with_transfer(manual)

        with self.assertRaises(ValidationError):
            delete_budget_with_transfer(manual.pk)

        self.assertEqual(self._snapshot(), before)

    def test_linking_existing_pair_preserves_records_and_is_repeatable(self):
        withdrawal = self._candidate()
        deposit = self._candidate(deposit=True)
        withdrawal.notes = "Original withdrawal note"
        deposit.notes = "Original deposit note"
        withdrawal.save()
        deposit.save()

        before = list(
            Budget.objects.order_by("pk").values()
        )

        transfer, created = link_existing_transfer(
            withdrawal.pk,
            deposit.pk,
        )
        repeated, created_again = link_existing_transfer(
            withdrawal.pk,
            deposit.pk,
        )

        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(repeated.pk, transfer.pk)
        self.assertEqual(BudgetTransfer.objects.count(), 1)
        self.assertEqual(
            list(Budget.objects.order_by("pk").values()),
            before,
        )

    def test_budget_cannot_be_reused_in_another_transfer(self):
        _, transfer = self._create_pair()

        extra_withdrawal = self._candidate()
        extra_deposit = self._candidate(deposit=True)
        extra_withdrawal.save()
        extra_deposit.save()

        before = self._snapshot()

        for withdrawal_id, deposit_id in (
            (transfer.withdrawal_id, extra_deposit.pk),
            (extra_withdrawal.pk, transfer.deposit_id),
        ):
            with self.subTest(
                withdrawal=withdrawal_id,
                deposit=deposit_id,
            ):
                with self.assertRaises(ValidationError):
                    link_existing_transfer(
                        withdrawal_id,
                        deposit_id,
                    )

        self.assertEqual(self._snapshot(), before)

    def test_deleting_either_side_removes_entire_pair(self):
        for role in ("withdrawal_id", "deposit_id"):
            with self.subTest(role=role):
                _, transfer = self._create_pair()
                expected_ids = {
                    transfer.withdrawal_id,
                    transfer.deposit_id,
                }

                deleted_ids = delete_budget_with_transfer(
                    getattr(transfer, role)
                )

                self.assertEqual(set(deleted_ids), expected_ids)
                self.assertEqual(Budget.objects.count(), 0)
                self.assertEqual(BudgetTransfer.objects.count(), 0)

    def test_partner_save_failure_rolls_back_first_budget(self):
        real_save = Budget.save

        def fail_on_partner(instance, *args, **kwargs):
            if instance.account_id == self.account_b.pk:
                self.assertEqual(Budget.objects.count(), 1)
                raise RuntimeError("Deliberate partner save failure")

            return real_save(instance, *args, **kwargs)

        with patch.object(Budget, "save", new=fail_on_partner):
            with self.assertRaisesMessage(
                RuntimeError,
                "Deliberate partner save failure",
            ):
                self._create_pair()

        self.assertEqual(Budget.objects.count(), 0)
        self.assertEqual(BudgetTransfer.objects.count(), 0)

    def test_delete_failure_restores_pair_and_link(self):
        _, transfer = self._create_pair()
        before = self._snapshot()

        queryset_class = type(Budget.objects.all())
        real_delete = queryset_class.delete

        def delete_then_fail(queryset):
            result = real_delete(queryset)
            self.assertEqual(Budget.objects.count(), 0)
            self.assertEqual(BudgetTransfer.objects.count(), 0)
            raise RuntimeError("Deliberate deletion failure")

        with patch.object(
            queryset_class,
            "delete",
            new=delete_then_fail,
        ):
            with self.assertRaisesMessage(
                RuntimeError,
                "Deliberate deletion failure",
            ):
                delete_budget_with_transfer(
                    transfer.withdrawal_id
                )

        self.assertEqual(self._snapshot(), before)

    def test_linked_transfer_cannot_become_ordinary_budget(self):
        saved, _ = self._create_pair()
        before = self._snapshot()

        saved.category = self.ordinary_category

        with self.assertRaisesMessage(
            ValidationError,
            "must retain an account category",
        ):
            save_budget_with_transfer(saved)

        self.assertEqual(self._snapshot(), before)
