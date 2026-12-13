from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import F, Sum

from budget.models import Account, Transaction


ZERO = Decimal("0.00")


def validate_import_balances(
    start_date,
    end_date,
    report_totals,
    *,
    projected_net=None,
):
    """
    Validate balances for all accounts represented in Budget.

    projected_net:
        None: calculate closing balance from database transactions.
        Decimal: calculate projected closing balance for a dry run.
    """
    accounts = list(Account.objects.order_by("pk"))

    if not accounts:
        raise ValidationError(
            "No accounts are available for balance validation."
        )

    problems = []

    for account in accounts:
        if account.opening_date is None:
            problems.append(
                f"{account.name}: opening date is missing."
            )
        elif account.opening_date > start_date:
            problems.append(
                f"{account.name}: report start precedes "
                f"the account's opening date."
            )

    if problems:
        raise ValidationError(problems)

    opening_seed = sum(
        (account.opening_balance for account in accounts),
        ZERO,
    )

    # Opening balances represent the start of opening_date.
    # Therefore transactions ON opening_date are included.
    eligible_transactions = Transaction.objects.filter(
        trn_date__gte=F("account__opening_date"),
    )

    prior_activity = (
        eligible_transactions
        .filter(trn_date__lt=start_date)
        .aggregate(total=Sum("amount"))["total"]
        or ZERO
    )

    beginning = opening_seed + prior_activity

    if projected_net is None:
        activity_through_end = (
            eligible_transactions
            .filter(trn_date__lte=end_date)
            .aggregate(total=Sum("amount"))["total"]
            or ZERO
        )

        closing = opening_seed + activity_through_end
        closing_label = "Database closing balance"
    else:
        closing = beginning + projected_net
        closing_label = "Projected closing balance"

    errors = []

    if beginning != report_totals["opening_balance"]:
        errors.append(
            "Beginning balance mismatch: "
            f"Quicken reports "
            f"{report_totals['opening_balance']:,.2f}; "
            f"Budget calculates {beginning:,.2f}."
        )

    if closing != report_totals["closing_balance"]:
        errors.append(
            "Closing balance mismatch: "
            f"Quicken reports "
            f"{report_totals['closing_balance']:,.2f}; "
            f"Budget calculates {closing:,.2f}."
        )

    if errors:
        raise ValidationError(errors)

    return {
        "beginning_balance": beginning,
        "closing_balance": closing,
        "closing_label": closing_label,
        "account_count": len(accounts),
    }