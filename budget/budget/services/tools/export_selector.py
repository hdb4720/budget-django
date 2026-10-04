from budget.budget.services.tools.export_context import (
    export_account_balance
)

def select_account_balance(context):
    paths = export_account_balance(
        context["account_balance"]
    )

    print("=" * 50)
    print("Account Balance audit files:")

    for path in paths:
        print(path)

    return True    