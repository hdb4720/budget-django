from django.core.exceptions import ValidationError

from budget.models import Account, Budget, Category


def prepare_transfer_partner(budget):
    """
    Return an unsaved matching Budget for a transfer.

    Return None for an ordinary category.
    Raise ValidationError when a transfer cannot be completed.

    This function does not save or modify database records.
    """
    category_path = budget.category.full_path

    is_transfer = (
        category_path.startswith("[")
        and category_path.endswith("]")
    )

    if not is_transfer:
        return None

    if budget.account_id is None:
        raise ValidationError(
            "Select an account for this transfer."
        )

    if budget.amount == 0:
        raise ValidationError(
            "A transfer amount must be greater or less than zero."
        )

    # Remove only the enclosing square brackets.
    partner_account_name = category_path[1:-1]

    try:
        partner_account = Account.objects.get(
            name=partner_account_name,
        )
    except Account.DoesNotExist:
        raise ValidationError(
            f"No account matches transfer category "
            f"'{category_path}'."
        ) from None

    if partner_account.pk == budget.account_id:
        raise ValidationError(
            "A transfer must use two different accounts."
        )

    # The other side's category represents this side's account.
    partner_category_path = f"[{budget.account.name}]"

    try:
        partner_category = Category.objects.get(
            full_path=partner_category_path,
        )
    except Category.DoesNotExist:
        raise ValidationError(
            f"The matching transfer category "
            f"'{partner_category_path}' does not exist. "
            f"Create and use it in Quicken, then import "
            f"the transactions before budgeting this transfer."
        ) from None

    return Budget(
        account=partner_account,
        category=partner_category,
        due_date=budget.due_date,
        amount=-budget.amount,
        type=budget.type,
        notes=budget.notes,
    )