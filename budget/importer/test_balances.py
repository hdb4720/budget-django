from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from budget.models import Account, Category, Transaction
from budget.importer.transform.balance_validation import (
    validate_import_balances,
)
from budget.importer.transform.import_engine import run_import


class ImportBalanceTests(TestCase):
    def setUp(self):
        self.opening_day = date(2026, 12, 1)
        self.start = date(2026, 12, 10)
        self.end = date(2026, 12, 12)

        self.checking = Account.objects.create(
            name="Balance Test Checking",
            short_name="CHECK",
            type="Checking",
            opening_date=self.opening_day,
            opening_balance=Decimal("100.00"),
        )

        # No transactions: this account must still contribute.
        self.savings = Account.objects.create(
            name="Balance Test Savings",
            short_name="SAVE",
            type="Saving",
            opening_date=self.opening_day,
            opening_balance=Decimal("5.02"),
        )

        self.category = Category.objects.create(
            name="Balance Test",
            full_path="Balance Test",
            level=0,
        )

        self._transaction(
            date(2026, 12, 1), "20.00", "On opening date"
        )
        self._transaction(
            date(2026, 12, 9), "-10.00", "Before report"
        )
        self._transaction(
            self.start, "-30.00", "On report start"
        )
        self._transaction(
            self.end, "50.00", "On report end"
        )
        self._transaction(
            date(2026, 12, 13), "-99.00", "After report"
        )

        # Beginning: 100 + 5.02 + 20 - 10 = 115.02
        # Activity: -30 + 50 = 20
        # Closing: 115.02 + 20 = 135.02
        self.totals = {
            "opening_balance": Decimal("115.02"),
            "closing_balance": Decimal("135.02"),
            "inflows": Decimal("50.00"),
            "outflows": Decimal("-30.00"),
            "period_net": Decimal("20.00"),
            "net": Decimal("20.00"),
        }

    def _transaction(self, day, amount, description):
        return Transaction.objects.create(
            account=self.checking,
            category=self.category,
            trn_date=day,
            description=description,
            memo="",
            amount=Decimal(amount),
            seq=0,
        )

    def _report_rows(self):
        return [
            {
                "account_name": self.checking.name,
                "category_path": self.category.full_path,
                "trn_date": self.start,
                "description": "On report start",
                "memo": "",
                "amount": Decimal("-30.00"),
                "seq": 0,
            },
            {
                "account_name": self.checking.name,
                "category_path": self.category.full_path,
                "trn_date": self.end,
                "description": "On report end",
                "memo": "",
                "amount": Decimal("50.00"),
                "seq": 0,
            },
        ]

    def _snapshot(self):
        return list(
            Transaction.objects.order_by("pk").values()
        )

    def test_accounts_without_activity_and_date_boundaries(self):
        result = validate_import_balances(
            self.start,
            self.end,
            self.totals,
        )

        self.assertEqual(result["account_count"], 2)
        self.assertEqual(
            result["beginning_balance"],
            Decimal("115.02"),
        )
        self.assertEqual(
            result["closing_balance"],
            Decimal("135.02"),
        )

    def test_missing_opening_balance_is_detected(self):
        self.savings.opening_balance = Decimal("0.00")
        self.savings.save(update_fields=["opening_balance"])

        with self.assertRaisesMessage(
            ValidationError,
            "Beginning balance mismatch",
        ):
            validate_import_balances(
                self.start,
                self.end,
                self.totals,
            )

    def test_incorrect_closing_balance_is_detected(self):
        wrong_totals = {
            **self.totals,
            "closing_balance": Decimal("136.02"),
        }

        with self.assertRaisesMessage(
            ValidationError,
            "Closing balance mismatch",
        ):
            validate_import_balances(
                self.start,
                self.end,
                wrong_totals,
            )

    def test_dry_run_projects_changes_without_posting(self):
        rows = self._report_rows()
        rows[0]["amount"] = Decimal("-40.00")

        changed_totals = {
            **self.totals,
            "outflows": Decimal("-40.00"),
            "period_net": Decimal("10.00"),
            "net": Decimal("10.00"),
            "closing_balance": Decimal("125.02"),
        }

        before = self._snapshot()

        result = run_import(
            rows,
            self.start,
            self.end,
            dry_run=True,
            report_totals=changed_totals,
        )

        self.assertEqual(result["summary"]["inserted"], 1)
        self.assertEqual(result["summary"]["deleted"], 1)
        self.assertEqual(
            result["balance_validation"]["closing_balance"],
            Decimal("125.02"),
        )
        self.assertEqual(self._snapshot(), before)

    def test_normal_import_validates_database_after_posting(self):
        rows = self._report_rows()
        rows[0]["amount"] = Decimal("-40.00")

        changed_totals = {
            **self.totals,
            "outflows": Decimal("-40.00"),
            "period_net": Decimal("10.00"),
            "net": Decimal("10.00"),
            "closing_balance": Decimal("125.02"),
        }

        result = run_import(
            rows,
            self.start,
            self.end,
            report_totals=changed_totals,
        )

        self.assertEqual(result["summary"]["inserted"], 1)
        self.assertEqual(result["summary"]["deleted"], 1)
        self.assertEqual(
            result["balance_validation"]["closing_balance"],
            Decimal("125.02"),
        )

        saved_amount = Transaction.objects.get(
            account=self.checking,
            trn_date=self.start,
            description="On report start",
        ).amount

        self.assertEqual(saved_amount, Decimal("-40.00"))

    def test_balance_mismatch_rolls_back_insert_and_delete(self):
        # The source rows and footer agree with each other.
        # Budget's incorrect opening seed causes the mismatch.
        self.savings.opening_balance = Decimal("0.00")
        self.savings.save(update_fields=["opening_balance"])

        rows = self._report_rows()
        rows[0]["amount"] = Decimal("-40.00")

        changed_totals = {
            **self.totals,
            "outflows": Decimal("-40.00"),
            "period_net": Decimal("10.00"),
            "net": Decimal("10.00"),
            "closing_balance": Decimal("125.02"),
        }

        before = self._snapshot()

        with self.assertRaisesMessage(
            ValidationError,
            "Beginning balance mismatch",
        ):
            run_import(
                rows,
                self.start,
                self.end,
                report_totals=changed_totals,
            )

        self.assertEqual(self._snapshot(), before)