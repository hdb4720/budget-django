# budget.budget.services.account_balance

from datetime import date

from django.utils import timezone

from budget.budget.services.budget_constants import ZERO


TYPE_LABELS = {
    "P": "Planned",
    "T": "Transient",
}

TYPE_ORDER = {
    "P": 10,
    "T": 20,
}




def build_balances(accounts, transactions, details):
    as_of_date = timezone.localdate()
    account_groups = {}

    def new_group():
        return {
            "amount": ZERO,
            "actual": ZERO,
            "difference": ZERO,
            "budget_count": 0,
        }

    # Seed every real account, including those without budgets.
    for account in accounts:
        if account.opening_date is None:
            raise ValueError(
                f"Account {account.id} has no opening date."
            )
        if account.opening_date > as_of_date:
            raise ValueError(
                f"Account {account.id} opens after the balance date."
            )

        account_groups[account.id] = {
            **new_group(),
            "key": f"account-{account.id}",
            "account_id": account.id,
            "account": account.short_name or account.name,
            "opening_date": account.opening_date,
            "opening_balance": account.opening_balance,
            "current_balance": account.opening_balance,
            "balance_as_of": as_of_date,
            "due_dates": {},
        }

    # Include transfers and all other imported transaction activity.
    for transaction in transactions:
        account_group = account_groups[transaction.account_id]

        if (
            account_group["opening_date"]
            <= transaction.trn_date
            <= as_of_date
        ):
            account_group["current_balance"] += transaction.amount

    # Group allocated budget details: Account → Date → Type.
    for detail_group in details.values():
        for detail in detail_group:
            if detail.budget_id in (None, 0):
                continue

            account_key = detail.account_id

            if account_key not in account_groups:
                if account_key is not None:
                    raise ValueError(
                        f"Budget {detail.budget_id} references "
                        f"account {account_key}, which was not supplied."
                    )

                account_groups[None] = {
                    **new_group(),
                    "key": "unassigned",
                    "account_id": None,
                    "account": "Unassigned",
                    "opening_date": None,
                    "opening_balance": None,
                    "current_balance": None,
                    "balance_as_of": as_of_date,
                    "due_dates": {},
                }

            account_group = account_groups[account_key]
            dates = account_group["due_dates"]

            if detail.due_date not in dates:
                dates[detail.due_date] = {
                    **new_group(),
                    "due_date": detail.due_date,
                    "types": {},
                }

            date_group = dates[detail.due_date]
            types = date_group["types"]

            if detail.type not in types:
                types[detail.type] = {
                    **new_group(),
                    "type": detail.type,
                    "type_label": TYPE_LABELS.get(
                        detail.type, "Unknown"
                    ),
                    "budgets": [],
                }

            type_group = types[detail.type]

            type_group["budgets"].append({
                "budget_id": detail.budget_id,
                "category_id": detail.category_id,
                "category": detail.category,
                "amount": detail.amount,
                "actual": detail.actual,
                "difference": detail.difference,
                "notes": detail.notes,
            })

            for group in (account_group, date_group, type_group):
                group["amount"] += detail.amount
                group["actual"] += detail.actual
                group["difference"] += detail.difference
                group["budget_count"] += 1

    # Sort, then carry ONE running balance through each account.
    balances = []

    for account_group in account_groups.values():
        date_groups = sorted(
            account_group["due_dates"].values(),
            key=lambda group: (
                group["due_date"] is None,
                group["due_date"] or date.max,
            ),
        )

        running_total = ZERO
        running_balance = account_group["current_balance"]

        minimum_balance = running_balance
        currently_negative = (
            running_balance is not None
            and running_balance < ZERO
        )
        has_negative_balance = currently_negative
        first_negative_date = None

        for date_group in date_groups:
            type_groups = sorted(
                date_group["types"].values(),
                key=lambda group: (
                    TYPE_ORDER.get(group["type"], 999),
                    group["type_label"],
                ),
            )

            for type_group in type_groups:
                type_group["budgets"].sort(
                    key=lambda budget: (
                        (budget["category"] or "").casefold(),
                        budget["budget_id"],
                    )
                )

                for budget in type_group["budgets"]:
                    running_total += budget["difference"]

                    budget["running_total"] = running_total
                    budget["running_balance"] = running_balance

                    if running_balance is not None:
                        running_balance += budget["difference"]

                        minimum_balance = min(
                            minimum_balance,
                            running_balance,
                        )

                        if (
                            running_balance < ZERO
                            and not has_negative_balance
                        ):
                            has_negative_balance = True
                            first_negative_date = date_group["due_date"]

                type_group["running_total"] = running_total
                type_group["running_balance"] = running_balance

            date_group["types"] = type_groups
            date_group["running_total"] = running_total
            date_group["running_balance"] = running_balance

        account_group["due_dates"] = date_groups
        account_group["running_total"] = running_total
        account_group["running_balance"] = running_balance
        account_group["minimum_balance"] = minimum_balance
        account_group["currently_negative"] = currently_negative
        account_group["has_negative_balance"] = has_negative_balance
        account_group["first_negative_date"] = first_negative_date
        balances.append(account_group)

    balances.sort(
        key=lambda group: (
            group["account_id"] is None,
            group["account"].casefold(),
        )
    )

    return balances

def export_balances_csv(balances, filename):
    import csv

    fields = [
        "account_id",
        "account",
        "type",
        "type_label",
        "due_date",
        "budget_id",
        "category_id",
        "category",
        "amount",
        "actual",
        "difference",
        "running_total",
        "running_balance",
        "notes",
    ]

    with open(filename, "w", newline="", encoding="utf-8-sig") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()

        for account_group in balances:
            for date_group in account_group["due_dates"]:
                for type_group in date_group["types"]:
                    for budget in type_group["budgets"]:
                        writer.writerow({
                            "account_id": account_group["account_id"],
                            "account": account_group["account"],
                            "type": type_group["type"],
                            "type_label": type_group["type_label"],
                            "due_date": date_group["due_date"],
                            "budget_id": budget["budget_id"],
                            "category_id": budget["category_id"],
                            "category": budget["category"],
                            "amount": budget["amount"],
                            "actual": budget["actual"],
                            "difference": budget["difference"],
                            "running_total": budget["running_total"],
                            "running_balance": budget["running_balance"],    
                            "notes": budget["notes"],
                        })

