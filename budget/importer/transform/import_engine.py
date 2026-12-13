from django.core.exceptions import ValidationError
from django.db import connection, transaction

from budget.models import (
    Account,
    Transaction
)
from budget.importer.persist.posting import post_transactions
from .reconcile import build_uid_db, build_uid_df
from .balance_validation import validate_import_balances


def _unique_map(rows, build_uid, source):
    """
    Build an identity map without silently discarding duplicates.
    seq is part of the identity.
    """
    result = {}

    for position, row in enumerate(rows, start=1):
        uid = build_uid(row)

        if uid in result:
            if source == "database":
                previous = result[uid]
                detail = (
                    f"Transaction IDs {previous.pk} and {row.pk} "
                    f"have the same identity, including seq."
                )
            else:
                detail = (
                    f"Parsed transaction {position} repeats an "
                    f"identity already encountered, including seq."
                )

            raise ValidationError(
                f"Duplicate identity in {source}. {detail} "
                f"No import changes were saved."
            )

        result[uid] = row

    return result


def _database_rows(start_date, end_date):
    return (
        Transaction.objects
        .filter(
            trn_date__gte=start_date,
            trn_date__lte=end_date,
        )
        .select_related("account", "category")
        .order_by("id")
    )


@transaction.atomic
def run_import(
    df_rows,
    df_start,
    df_end,
    dry_run=False,
    display_results=False,
    report_totals=None,
):
    # Validate the report's scope before any database changes.
    if (
        df_start is None
        or df_end is None
        or df_start > df_end
    ):
        raise ValidationError(
            "The report must have a valid start and end date."
        )

    df_rows = list(df_rows)

    # Empty-report imports remain unsupported. Refuse them
    # rather than risk deleting the report's entire date range.
    if not df_rows:
        raise ValidationError(
            "The report contains no parsed transactions. "
            "No import changes were saved."
        )

    for position, row in enumerate(df_rows, start=1):
        if not df_start <= row["trn_date"] <= df_end:
            raise ValidationError(
                f"Parsed transaction {position} is outside "
                f"the report's date range."
            )

    df_map = _unique_map(
        df_rows,
        build_uid_df,
        "report",
    )

    # Protect account opening values and transaction data while
    # calculating and validating the import.
    account_table = connection.ops.quote_name(
        Account._meta.db_table
    )
    transaction_table = connection.ops.quote_name(
        Transaction._meta.db_table
    )

    with connection.cursor() as cursor:
        cursor.execute(
            f"LOCK TABLE {account_table}, {transaction_table} "
            f"IN SHARE ROW EXCLUSIVE MODE"
        )

    db_map = _unique_map(
        _database_rows(df_start, df_end),
        build_uid_db,
        "database",
    )

    db_uids = set(db_map)
    df_uids = set(df_map)

    # Preserve report order for insertions and ID order for deletions.
    rows_to_insert = [
        dict(row)
        for uid, row in df_map.items()
        if uid not in db_uids
    ]

    rows_to_delete = [
        {
            "id": row.pk,
            "account_name": row.account.name,
            "category_path": (
                row.category.full_path
                if row.category_id is not None
                else None
            ),
            "trn_date": row.trn_date,
            "description": row.description,
            "memo": row.memo,
            "amount": row.amount,
            "seq": row.seq,
        }
        for uid, row in db_map.items()
        if uid not in df_uids
    ]

    if dry_run:
        summary = {
            "inserted": len(rows_to_insert),
            "deleted": len(rows_to_delete),
            "kept": len(db_uids & df_uids),
            "total_imported": len(df_map),
        }
    else:
        summary = post_transactions(
            rows_to_insert,
            rows_to_delete,
        )

        # Independently read back the result before committing.
        final_map = _unique_map(
            _database_rows(df_start, df_end),
            build_uid_db,
            "database",
        )

        final_uids = set(final_map)

        if final_uids != df_uids:
            missing = len(df_uids - final_uids)
            unexpected = len(final_uids - df_uids)

            raise ValidationError(
                "Import verification failed: "
                f"{missing} missing and "
                f"{unexpected} unexpected transaction identities. "
                "All import changes were rolled back."
            )

        summary["kept"] = len(db_uids & df_uids)
        summary["total_imported"] = len(df_map)

    balance_validation = None

    if report_totals is not None:
        balance_validation = validate_import_balances(
            df_start,
            df_end,
            report_totals,
            projected_net=(
                report_totals["net"]
                if dry_run
                else None
            ),
        )

    return {
        "dry_run": dry_run,
        "display_results": display_results,
        "df_start": df_start,
        "df_end": df_end,
        "rows_to_insert": rows_to_insert,
        "rows_to_delete": rows_to_delete,
        "summary": summary,
        "report_totals": report_totals,
        "balance_validation": balance_validation,
    }
