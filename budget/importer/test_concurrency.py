from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Event
from time import monotonic, sleep

from django.db import connection, connections
from django.test import TransactionTestCase

from budget.models import Account, Category, Transaction
from budget.importer.transform.import_engine import run_import


class ImportConcurrencyTests(TransactionTestCase):
    def test_second_import_waits_then_reads_committed_results(self):
        account = Account.objects.create(
            name="Concurrent Import Checking",
            short_name="CONCURRENT",
            type="Checking",
            opening_balance=Decimal("0.00"),
        )

        category = Category.objects.create(
            name="Concurrent Import",
            full_path="Concurrent Import",
            level=0,
        )

        day = date(2026, 12, 10)

        row = {
            "account_name": account.name,
            "category_path": category.full_path,
            "trn_date": day,
            "description": "Concurrent test transaction",
            "memo": "",
            "amount": Decimal("-10.00"),
            "seq": 0,
        }

        first_has_lock = Event()
        second_requests_lock = Event()
        release_first = Event()
        backend_ids = {}

        def worker(name):
            # Django provides a separate connection in each thread.
            db = connections["default"]

            try:
                with db.cursor() as cursor:
                    # Bound database waits if the test fails.
                    cursor.execute("SET lock_timeout = '15s'")
                    cursor.execute("SET statement_timeout = '30s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    backend_ids[name] = cursor.fetchone()[0]

                def observe_lock(
                    execute, sql, params, many, context
                ):
                    is_table_lock = (
                        sql.lstrip().upper().startswith("LOCK TABLE ")
                    )

                    if is_table_lock and name == "second":
                        second_requests_lock.set()

                    result = execute(sql, params, many, context)

                    if is_table_lock and name == "first":
                        first_has_lock.set()

                        if not release_first.wait(timeout=20):
                            raise RuntimeError(
                                "Timed out waiting to release first import"
                            )

                    return result

                with db.execute_wrapper(observe_lock):
                    return run_import(
                        df_rows=[dict(row)],
                        df_start=day,
                        df_end=day,
                    )
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(worker, "first")

            try:
                self.assertTrue(
                    first_has_lock.wait(timeout=5),
                    "First import did not acquire its table lock",
                )

                second = pool.submit(worker, "second")

                self.assertTrue(
                    second_requests_lock.wait(timeout=5),
                    "Second import did not request its table lock",
                )

                self.assertNotEqual(
                    backend_ids["first"],
                    backend_ids["second"],
                )

                # Ask PostgreSQL whether the first connection
                # is actually blocking the second.
                blocked = False
                deadline = monotonic() + 5

                while monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT %s = ANY(pg_blocking_pids(%s))",
                            [
                                backend_ids["first"],
                                backend_ids["second"],
                            ],
                        )
                        blocked = cursor.fetchone()[0]

                    if blocked:
                        break

                    sleep(0.02)

                self.assertTrue(
                    blocked,
                    "PostgreSQL did not show the second import "
                    "waiting for the first",
                )
                self.assertFalse(second.done())
            finally:
                # Always release the first worker, even on failure.
                release_first.set()

            first_result = first.result(timeout=20)
            second_result = second.result(timeout=20)

        self.assertEqual(
            first_result["summary"]["inserted"], 1
        )
        self.assertEqual(
            second_result["summary"]["inserted"], 0
        )
        self.assertEqual(
            second_result["summary"]["deleted"], 0
        )
        self.assertEqual(
            second_result["summary"]["kept"], 1
        )

        actual = list(
            Transaction.objects.values_list(
                "account_id",
                "category_id",
                "trn_date",
                "description",
                "memo",
                "amount",
                "seq",
            )
        )

        self.assertEqual(
            actual,
            [
                (
                    account.pk,
                    category.pk,
                    day,
                    "Concurrent test transaction",
                    "",
                    Decimal("-10.00"),
                    0,
                ),
            ],
        )
