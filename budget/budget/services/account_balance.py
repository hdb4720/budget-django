from budget.budget.services.budget_constants import ZERO


TYPE_ORDER = {
    "P": 10,
    "T": 20,
}


def build_account_balance(budgets):
    account_groups = {}

    for budget in budgets:
        account_key = budget.account_id
        if account_key not in account_groups:
            account_groups[account_key] = {
                "key": (
                    f"account-{account_key}"
                    if account_key is not None
                    else "unassigned"
                ),
                "account_id": account_key,
                "account": (
                    budget.account.short_name
                    if budget.account_id
                    else "Unassigned"
                ),
                "amount": ZERO,
                "budget_count": 0,
                "types": {},
            }
        account_group = account_groups[account_key]
        
        if budget.type not in account_group["types"]:
            account_group["types"][budget.type] = {
                "type": budget.type,
                "type_label": budget.get_type_display(),
                "amount": ZERO,
                "budget_count": 0,
                "due_dates": {},
            }
        type_group = account_group["types"][budget.type]
        
        if budget.due_date not in type_group["due_dates"]:
            type_group["due_dates"][budget.due_date] = {
                "due_date": budget.due_date,
                "amount": ZERO,
                "budget_count": 0,
                "budgets": [],
            }
        due_date_group = type_group["due_dates"][
            budget.due_date
        ]
        
        budget_row = {
            "budget_id": budget.id,
            "category_id": budget.category_id,
            "category": budget.category.full_path,
            "amount": budget.amount,
            "notes": budget.notes,
        }
        due_date_group["budgets"].append(budget_row)
        due_date_group["amount"] += budget.amount
        due_date_group["budget_count"] += 1

        type_group["amount"] += budget.amount
        type_group["budget_count"] += 1

        account_group["amount"] += budget.amount
        account_group["budget_count"] += 1

    balance = []
    for account_group in account_groups.values():
        type_groups = []
        for type_group in account_group["types"].values():
            due_date_groups = list(
                type_group["due_dates"].values()
            )
            due_date_groups.sort(
                key=lambda group: group["due_date"]
            )
            running_total = ZERO
            for due_date_group in due_date_groups:
                running_total += due_date_group["amount"]
                due_date_group["running_total"] = running_total            
            for due_date_group in due_date_groups:
                due_date_group["budgets"].sort(
                    key=lambda budget: (
                        budget["category"].casefold(),
                        budget["budget_id"],
                    )
                )
            type_group["due_dates"] = due_date_groups
            type_groups.append(type_group)
        type_groups.sort(
            key=lambda group: (
                TYPE_ORDER.get(group["type"], 999),
                group["type_label"].casefold(),
            )
        )
        account_group["types"] = type_groups
        balance.append(account_group)
    balance.sort(
        key=lambda group: (
            group["account_id"] is None,
            group["account"].casefold(),
        )
    )
    return balance

