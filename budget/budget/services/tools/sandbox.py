# budget/budget/services/tools/sandbox.py
from budget.budget.services.tools.export_selector import (
    select_account_balance,
)

from budget.budget.services.account_balance import (
    export_balances_csv
)


def sandbox (context):
    breakpoint()
    pass

    # select_account_balance(context)
    
def export_balances(context):
    balances = context["balances"]
    export_balances_csv(balances, "./tmp/balances_audit.csv")    
    return True

