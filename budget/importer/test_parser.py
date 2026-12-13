from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from openpyxl import Workbook

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from budget.importer.layouts.quicken import QUICKEN_LAYOUT
from budget.importer.parser.transaction_parser import parse_excel


class ReportWorkbookMixin:
    def _details(self):
        return [
            [
                None, "Test Checking", "Income", "",
                date(2026, 12, 10), "Income", 100.00, None,
            ],
            [
                None, "Test Checking", "Shop", "",
                date(2026, 12, 11), "Groceries", -20.00, None,
            ],
            [
                None, None, None, "",
                None, "Sales Tax", -2.00, None,
            ],
            [
                None, "Test Checking", "Gift", "",
                date(2026, 12, 12), "Gifts", -5.00, None,
            ],
            [
                None, "Test Checking", "Gift", "",
                date(2026, 12, 12), "Gifts", -5.00, None,
            ],
        ]

    def _workbook(self, details=None, footer_changes=None):
        if details is None:
            details = self._details()

        workbook = Workbook()
        sheet = workbook.active

        sheet.append(["Transaction Report - Test"])
        sheet.append([None])
        sheet.append(["12/01/2026 through 12/31/2026"])
        sheet.append([None])
        sheet.append([
            None, "Account", "Description", "Memo",
            "Date", "Category", "Amount", "Num",
        ])
        sheet.append([None])
        sheet.append([None])
        sheet.append([
            None, 10.00, None, None,
            None, None, None, 10.00,
        ])

        for row in details:
            sheet.append(row)

        footer_start = 9 + len(details)

        # Fixed expected amounts:
        # Inflows 100; outflows -32; net 68.
        # Opening 10 + net 68 = closing 78.
        for value in (
            68.00, None,
            78.00, None,
            100.00, None,
            -32.00, None,
            68.00,
        ):
            sheet.append([
                None, value, None, None,
                None, None, None, value,
            ])

        offsets = {
            "period_net": 0,
            "closing_balance": 2,
            "inflows": 4,
            "outflows": 6,
            "net": 8,
        }

        for (name, column), value in (
            footer_changes or {}
        ).items():
            sheet.cell(
                row=footer_start + offsets[name],
                column=column,
            ).value = value

        output = BytesIO()
        workbook.save(output)
        workbook.close()
        output.seek(0)
        return output

    def _parse(self, **options):
        with self._workbook(**options) as report:
            return parse_excel(
                report,
                QUICKEN_LAYOUT,
                include_totals=True,
            )


class QuickenParserTests(ReportWorkbookMixin, SimpleTestCase):
    def test_valid_report_returns_dates_rows_and_footer(self):
        rows, start, end, totals = self._parse()

        self.assertEqual(start, date(2026, 12, 1))
        self.assertEqual(end, date(2026, 12, 31))
        self.assertEqual(len(rows), 5)

        self.assertEqual(rows[0], {
            "account_name": "Test Checking",
            "description": "Income",
            "memo": "",
            "trn_date": date(2026, 12, 10),
            "category_path": "Income",
            "amount": Decimal("100.00"),
            "seq": 0,
        })

        self.assertEqual(totals, {
            "opening_balance": Decimal("10.00"),
            "period_net": Decimal("68.00"),
            "closing_balance": Decimal("78.00"),
            "inflows": Decimal("100.00"),
            "outflows": Decimal("-32.00"),
            "net": Decimal("68.00"),
            "parsed_count": 5,
        })

    def test_default_return_still_contains_three_values(self):
        with self._workbook() as report:
            result = parse_excel(report, QUICKEN_LAYOUT)

        self.assertEqual(len(result), 3)
        self.assertEqual(len(result[0]), 5)

    def test_split_inherits_account_date_and_description(self):
        rows, _, _, _ = self._parse()

        self.assertEqual(rows[2], {
            "account_name": "Test Checking",
            "description": "Shop",
            "memo": "",
            "trn_date": date(2026, 12, 11),
            "category_path": "Sales Tax",
            "amount": Decimal("-2.00"),
            "seq": 0,
        })

    def test_identical_report_rows_receive_distinct_seq(self):
        rows, _, _, _ = self._parse()

        gifts = [
            row for row in rows
            if row["category_path"] == "Gifts"
        ]

        self.assertEqual(
            [row["seq"] for row in gifts],
            [0, 1],
        )
        self.assertEqual(
            [row["amount"] for row in gifts],
            [Decimal("-5.00"), Decimal("-5.00")],
        )

    def test_different_memo_starts_a_separate_seq(self):
        details = self._details()
        details[-1][3] = "Different recipient"

        rows, _, _, _ = self._parse(details=details)

        gifts = [
            row for row in rows
            if row["category_path"] == "Gifts"
        ]

        self.assertEqual(
            [row["seq"] for row in gifts],
            [0, 0],
        )
        self.assertEqual(
            [row["memo"] for row in gifts],
            ["", "Different recipient"],
        )

    def test_missing_footer_amount_is_rejected(self):
        with self.assertRaisesMessage(
            ValidationError,
            "Missing or invalid monetary value",
        ):
            self._parse(footer_changes={
                ("inflows", 2): None,
                ("inflows", 8): None,
            })

    def test_repeated_footer_columns_must_agree(self):
        with self.assertRaisesMessage(
            ValidationError,
            "repeated values disagree",
        ):
            self._parse(footer_changes={
                ("inflows", 8): 101.00,
            })

    def test_opening_plus_net_must_equal_closing(self):
        with self.assertRaisesMessage(
            ValidationError,
            "Opening balance plus net total",
        ):
            self._parse(footer_changes={
                ("closing_balance", 2): 79.00,
                ("closing_balance", 8): 79.00,
            })

    def test_period_activity_must_equal_footer_net(self):
        with self.assertRaisesMessage(
            ValidationError,
            "Reported period activity",
        ):
            self._parse(footer_changes={
                ("period_net", 2): 69.00,
                ("period_net", 8): 69.00,
            })

    def test_matching_net_cannot_hide_wrong_inflows_and_outflows(self):
        # 101 - 33 still equals 68, but neither gross total
        # matches the actual transactions.
        with self.assertRaises(ValidationError) as caught:
            self._parse(footer_changes={
                ("inflows", 2): 101.00,
                ("inflows", 8): 101.00,
                ("outflows", 2): -33.00,
                ("outflows", 8): -33.00,
            })

        messages = " ".join(caught.exception.messages)
        self.assertIn("Inflows mismatch", messages)
        self.assertIn("Outflows mismatch", messages)

    def test_missing_transaction_is_detected_by_footer(self):
        details = self._details()
        details.pop()

        with self.assertRaisesMessage(
            ValidationError,
            "Outflows mismatch",
        ):
            self._parse(details=details)


class ImportFooterViewTests(ReportWorkbookMixin, TestCase):
    def test_invalid_footer_is_displayed_without_posting(self):
        user = get_user_model().objects.create_user(
            username="import-footer-test",
            is_staff=True,
        )
        self.client.force_login(user)

        with self._workbook(footer_changes={
            ("closing_balance", 2): 79.00,
            ("closing_balance", 8): 79.00,
        }) as report:
            upload = SimpleUploadedFile(
                "report.xlsx",
                report.read(),
                content_type=(
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet"
                ),
            )

        with patch(
            "budget.importer.views_importer.run_import"
        ) as mocked_import:
            response = self.client.post(
                reverse("transaction_import"),
                {
                    "file": upload,
                    "layout": "quicken",
                    "display_results": "on",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "importer/import_form.html",
        )
        self.assertContains(
            response,
            "Opening balance plus net total",
        )
        self.assertTrue(
            response.context["form"].non_field_errors()
        )
        mocked_import.assert_not_called()