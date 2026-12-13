from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase

from budget.models import Account, Category, Transaction
from budget.importer.transform import import_engine


class ImportIntegrityTests(TestCase):
    def setUp(self):
        self.day = date(2026, 12, 10)

        self.account = Account.objects.create(
            name="Importer Test Checking",
            short_name="TEST",
            type="Checking",
            opening_balance=Decimal("0.00"),
        )

        self.category = Category.objects.create(
            name="Importer Test",
            full_path="Importer Test",
            level=0,
        )

        self.original = Transaction.objects.create(
            account=self.account,
            category=self.category,
            trn_date=self.day,
            description="Original transaction",
            memo="",
            amount=Decimal("-5.00"),
            seq=0,
        )

    def _row(self, **changes):
        row = {
            "account_name": self.account.name,
            "category_path": self.category.full_path,
            "trn_date": self.day,
            "description": "Replacement transaction",
            "memo": "",
            "amount": Decimal("-10.00"),
            "seq": 0,
        }
        row.update(changes)
        return row

    def _run(self, rows, **options):
        return import_engine.run_import(
            df_rows=rows,
            df_start=self.day,
            df_end=self.day,
            **options,
        )

    def _snapshot(self):
        """Capture all fields, not just row counts."""
        return {
            "accounts": list(
                Account.objects.order_by("pk").values()
            ),
            "categories": list(
                Category.objects.order_by("pk").values()
            ),
            "transactions": list(
                Transaction.objects.order_by("pk").values()
            ),
        }

    def test_absolute_duplicate_report_identity_is_rejected(self):
        before = self._snapshot()
        row = self._row()

        with self.assertRaisesMessage(
            ValidationError,
            "Duplicate identity in report",
        ):
            self._run([row, dict(row)])

        self.assertEqual(self._snapshot(), before)

    def test_identical_transactions_with_different_seq_are_preserved(self):
        result = self._run([
            self._row(seq=0),
            self._row(seq=1),
        ])

        self.assertEqual(result["summary"]["inserted"], 2)
        self.assertEqual(result["summary"]["deleted"], 1)

        actual = list(
            Transaction.objects.order_by("seq").values_list(
                "account_id",
                "category_id",
                "trn_date",
                "description",
                "memo",
                "amount",
                "seq",
            )
        )

        expected = [
            (
                self.account.pk,
                self.category.pk,
                self.day,
                "Replacement transaction",
                "",
                Decimal("-10.00"),
                seq,
            )
            for seq in (0, 1)
        ]

        self.assertEqual(actual, expected)

    def test_repeat_import_makes_no_changes(self):
        rows = [self._row()]
        self._run(rows)
        before = self._snapshot()

        result = self._run(rows)

        self.assertEqual(result["summary"]["inserted"], 0)
        self.assertEqual(result["summary"]["deleted"], 0)
        self.assertEqual(result["summary"]["kept"], 1)
        self.assertEqual(self._snapshot(), before)

    def test_dry_run_does_not_apply_pending_changes(self):
        before = self._snapshot()

        result = self._run(
            [self._row()],
            dry_run=True,
        )

        self.assertEqual(result["summary"]["inserted"], 1)
        self.assertEqual(result["summary"]["deleted"], 1)
        self.assertEqual(self._snapshot(), before)

    def test_failure_after_posting_rolls_back_all_changes(self):
        before = self._snapshot()
        real_post = import_engine.post_transactions

        def post_then_fail(inserts, deletes):
            summary = real_post(inserts, deletes)

            # Confirm that real insertion and deletion happened
            # before deliberately raising an error.
            self.assertEqual(summary["inserted"], 1)
            self.assertEqual(summary["deleted"], 1)
            self.assertFalse(
                Transaction.objects.filter(
                    pk=self.original.pk
                ).exists()
            )

            raise RuntimeError("Deliberate failure after posting")

        with patch.object(
            import_engine,
            "post_transactions",
            side_effect=post_then_fail,
        ):
            with self.assertRaisesMessage(
                RuntimeError,
                "Deliberate failure after posting",
            ):
                self._run([self._row()])

        self.assertEqual(self._snapshot(), before)

    def test_failed_readback_verification_rolls_back_changes(self):
        before = self._snapshot()
        real_post = import_engine.post_transactions

        def post_then_remove_result(inserts, deletes):
            summary = real_post(inserts, deletes)

            # Simulate a faulty posting result: remove the row
            # that the importer expects to find during read-back.
            Transaction.objects.filter(
                account=self.account,
                trn_date=self.day,
                description="Replacement transaction",
            ).delete()

            return summary

        with patch.object(
            import_engine,
            "post_transactions",
            side_effect=post_then_remove_result,
        ):
            with self.assertRaisesMessage(
                ValidationError,
                "Import verification failed",
            ):
                self._run([self._row()])

        self.assertEqual(self._snapshot(), before)

    def test_transactions_outside_report_dates_are_unchanged(self):
        outside = Transaction.objects.create(
            account=self.account,
            category=self.category,
            trn_date=self.day - timedelta(days=1),
            description="Outside report range",
            memo="Keep this transaction",
            amount=Decimal("-25.00"),
            seq=0,
        )

        before = Transaction.objects.filter(
            pk=outside.pk
        ).values().get()

        self._run([self._row()])

        after = Transaction.objects.filter(
            pk=outside.pk
        ).values().get()

        self.assertEqual(after, before)
