from decimal import Decimal


from budget.budget.services.tools.export_to_csv import (
    write_csv,
)

def export_account_balance(account_balance):
    account_rows = []
    type_rows = []
    due_date_rows = []
    budget_rows = []
    check_rows = []

    for account_group in account_balance:
        account_detail_amount = Decimal("0.00")
        account_detail_count = 0

        for type_group in account_group["types"]:
            type_detail_amount = Decimal("0.00")
            type_detail_count = 0

            for due_date_group in type_group["due_dates"]:
                due_detail_amount = sum(
                    (
                        budget["amount"]
                        for budget
                        in due_date_group["budgets"]
                    ),
                    Decimal("0.00"),
                )

                due_detail_count = len(
                    due_date_group["budgets"]
                )

                for budget in due_date_group["budgets"]:
                    budget_rows.append({
                        "account_key": account_group["key"],
                        "account_id": account_group["account_id"],
                        "account": account_group["account"],
                        "type": type_group["type"],
                        "type_label": type_group["type_label"],
                        "due_date": due_date_group["due_date"],
                        "budget_id": budget["budget_id"],
                        "category_id": budget["category_id"],
                        "category": budget["category"],
                        "budget_amount": budget["amount"],
                        "notes": budget["notes"],
                    })

                due_date_rows.append({
                    "account_key": account_group["key"],
                    "account_id": account_group["account_id"],
                    "account": account_group["account"],
                    "type": type_group["type"],
                    "type_label": type_group["type_label"],
                    "due_date": due_date_group["due_date"],
                    "budget_count": (
                        due_date_group["budget_count"]
                    ),
                    "amount": due_date_group["amount"],
                    "running_total": (
                        due_date_group["running_total"]
                    ),
                    "detail_count": due_detail_count,
                    "detail_amount": due_detail_amount,
                    "count_difference": (
                        due_date_group["budget_count"]
                        - due_detail_count
                    ),
                    "amount_difference": (
                        due_date_group["amount"]
                        - due_detail_amount
                    ),
                })

                check_rows.append({
                    "level": "Due Date",
                    "account": account_group["account"],
                    "type": type_group["type_label"],
                    "due_date": due_date_group["due_date"],
                    "stored_count": (
                        due_date_group["budget_count"]
                    ),
                    "calculated_count": due_detail_count,
                    "count_difference": (
                        due_date_group["budget_count"]
                        - due_detail_count
                    ),
                    "stored_amount": due_date_group["amount"],
                    "calculated_amount": due_detail_amount,
                    "amount_difference": (
                        due_date_group["amount"]
                        - due_detail_amount
                    ),
                })

                type_detail_amount += due_detail_amount
                type_detail_count += due_detail_count

            type_rows.append({
                "account_key": account_group["key"],
                "account_id": account_group["account_id"],
                "account": account_group["account"],
                "type": type_group["type"],
                "type_label": type_group["type_label"],
                "budget_count": type_group["budget_count"],
                "amount": type_group["amount"],
                "detail_count": type_detail_count,
                "detail_amount": type_detail_amount,
                "count_difference": (
                    type_group["budget_count"]
                    - type_detail_count
                ),
                "amount_difference": (
                    type_group["amount"]
                    - type_detail_amount
                ),
            })

            check_rows.append({
                "level": "Type",
                "account": account_group["account"],
                "type": type_group["type_label"],
                "due_date": "",
                "stored_count": type_group["budget_count"],
                "calculated_count": type_detail_count,
                "count_difference": (
                    type_group["budget_count"]
                    - type_detail_count
                ),
                "stored_amount": type_group["amount"],
                "calculated_amount": type_detail_amount,
                "amount_difference": (
                    type_group["amount"]
                    - type_detail_amount
                ),
            })

            account_detail_amount += type_detail_amount
            account_detail_count += type_detail_count

        account_rows.append({
            "account_key": account_group["key"],
            "account_id": account_group["account_id"],
            "account": account_group["account"],
            "budget_count": account_group["budget_count"],
            "amount": account_group["amount"],
            "detail_count": account_detail_count,
            "detail_amount": account_detail_amount,
            "count_difference": (
                account_group["budget_count"]
                - account_detail_count
            ),
            "amount_difference": (
                account_group["amount"]
                - account_detail_amount
            ),
        })

        check_rows.append({
            "level": "Account",
            "account": account_group["account"],
            "type": "",
            "due_date": "",
            "stored_count": account_group["budget_count"],
            "calculated_count": account_detail_count,
            "count_difference": (
                account_group["budget_count"]
                - account_detail_count
            ),
            "stored_amount": account_group["amount"],
            "calculated_amount": account_detail_amount,
            "amount_difference": (
                account_group["amount"]
                - account_detail_amount
            ),
        })

    paths = []

    paths.append(
        write_csv(
            "account_balance_budgets.csv",
            [
                "account_key",
                "account_id",
                "account",
                "type",
                "type_label",
                "due_date",
                "budget_id",
                "category_id",
                "category",
                "budget_amount",
                "notes",
            ],
            budget_rows,
        )
    )

    paths.append(
        write_csv(
            "account_balance_due_dates.csv",
            [
                "account_key",
                "account_id",
                "account",
                "type",
                "type_label",
                "due_date",
                "budget_count",
                "amount",
                "running_total",
                "detail_count",
                "detail_amount",
                "count_difference",
                "amount_difference",
            ],
            due_date_rows,
        )
    )

    paths.append(
        write_csv(
            "account_balance_types.csv",
            [
                "account_key",
                "account_id",
                "account",
                "type",
                "type_label",
                "budget_count",
                "amount",
                "detail_count",
                "detail_amount",
                "count_difference",
                "amount_difference",
            ],
            type_rows,
        )
    )

    paths.append(
        write_csv(
            "account_balance_accounts.csv",
            [
                "account_key",
                "account_id",
                "account",
                "budget_count",
                "amount",
                "detail_count",
                "detail_amount",
                "count_difference",
                "amount_difference",
            ],
            account_rows,
        )
    )

    paths.append(
        write_csv(
            "account_balance_checks.csv",
            [
                "level",
                "account",
                "type",
                "due_date",
                "stored_count",
                "calculated_count",
                "count_difference",
                "stored_amount",
                "calculated_amount",
                "amount_difference",
            ],
            check_rows,
        )
    )

    return paths

