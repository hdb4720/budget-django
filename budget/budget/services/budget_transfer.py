from django.core.exceptions import ValidationError
from django.db import (
    connection,
    transaction,
)
from django.db.models import Q
from django.utils import timezone

from budget.models import (
    Account,
    Budget,
    Category,
    BudgetTransfer,
)


def _lock_budget_operations():
    """Call only from inside transaction.atomic()."""
    budget_table = connection.ops.quote_name(
        Budget._meta.db_table
    )
    transfer_table = connection.ops.quote_name(
        BudgetTransfer._meta.db_table
    )

    with connection.cursor() as cursor:
        cursor.execute(
            f"LOCK TABLE {budget_table}, {transfer_table} "
            f"IN SHARE ROW EXCLUSIVE MODE"
        )


def get_budget_transfer(budget_id):
    """Find membership in either role; reject ambiguous membership."""
    try:
        return BudgetTransfer.objects.get(
            Q(withdrawal_id=budget_id)
            | Q(deposit_id=budget_id)
        )
    except BudgetTransfer.DoesNotExist:
        return None
    except BudgetTransfer.MultipleObjectsReturned:
        raise ValidationError(
            f"Budget {budget_id} belongs to multiple transfers. "
            "Correct its transfer links before continuing."
        ) from None


def _has_transfer_category(budget):
    path = budget.category.full_path
    return path.startswith("[") and path.endswith("]")


def _get_existing_budget(budget_id):
    try:
        return Budget.objects.get(pk=budget_id)
    except Budget.DoesNotExist:
        raise ValidationError(
            "This budget no longer exists. Reload Budget Manager."
        ) from None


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


@transaction.atomic
def link_existing_transfer(withdrawal_id, deposit_id):
    """
    Validate and link two existing budgets.

    Returns (transfer, created).
    Does not change either Budget record.
    """
    _lock_budget_operations()
    if withdrawal_id == deposit_id:
        raise ValidationError(
            "A transfer requires two different budgets."
        )

    # Always lock in ID order so competing link operations
    # acquire their budget locks consistently.
    budgets = {
        budget.pk: budget
        for budget in (
            Budget.objects.select_for_update()
            .filter(pk__in=[withdrawal_id, deposit_id])
            .order_by("pk")
        )
    }

    if len(budgets) != 2:
        raise ValidationError(
            "One or both transfer budgets no longer exist."
        )

    withdrawal = budgets[withdrawal_id]
    deposit = budgets[deposit_id]

    if withdrawal.amount >= 0 or deposit.amount <= 0:
        raise ValidationError(
            "The withdrawal must be negative and "
            "the deposit must be positive."
        )

    expected_partner = prepare_transfer_partner(withdrawal)

    if expected_partner is None:
        raise ValidationError(
            "The withdrawal category must represent an account."
        )

    errors = []

    if deposit.account_id != expected_partner.account_id:
        errors.append(
            "The deposit account does not match "
            "the withdrawal's transfer category."
        )

    if deposit.category_id != expected_partner.category_id:
        errors.append(
            "The deposit category does not represent "
            "the withdrawal account."
        )

    if deposit.amount != expected_partner.amount:
        errors.append(
            "Transfer amounts must be equal and opposite."
        )

    if deposit.due_date != expected_partner.due_date:
        errors.append(
            "Both transfer budgets must have the same due date."
        )

    if deposit.type != expected_partner.type:
        errors.append(
            "Both transfer budgets must have the same budget type."
        )

    if errors:
        raise ValidationError(errors)

    # Check BOTH roles: the model's two OneToOne fields alone
    # do not prevent membership in the opposite role elsewhere.
    existing_links = list(
        BudgetTransfer.objects.filter(
            Q(withdrawal_id__in=budgets)
            | Q(deposit_id__in=budgets)
        )
    )

    if existing_links:
        if len(existing_links) == 1:
            existing = existing_links[0]

            if (
                existing.withdrawal_id == withdrawal_id
                and existing.deposit_id == deposit_id
            ):
                return existing, False

        raise ValidationError(
            "At least one budget already belongs "
            "to another transfer."
        )

    transfer = BudgetTransfer.objects.create(
        withdrawal=withdrawal,
        deposit=deposit,
    )

    return transfer, True


@transaction.atomic
def save_budget_with_transfer(budget):
    """
    Save an ordinary budget or a complete transfer.

    budget may be an unsaved Budget or an edited existing Budget.
    Returns (saved_budget, transfer_or_none).
    """
    _lock_budget_operations()

    transfer = None

    if budget.pk is not None:
        original = _get_existing_budget(budget.pk)
        transfer = get_budget_transfer(budget.pk)

        # Do not generate a duplicate partner for a manually
        # entered transfer that already has an unlinked partner.
        if transfer is None and _has_transfer_category(original):
            raise ValidationError(
                "This existing transfer budget must be linked "
                "to its matching budget before it can be updated."
            )

    budget.full_clean()
    prepared_partner = prepare_transfer_partner(budget)

    if transfer is not None and prepared_partner is None:
        raise ValidationError(
            "A linked transfer must retain an account category. "
            "It cannot be changed into an ordinary budget here."
        )

    now = timezone.now()
    budget.updated_at = now

    if prepared_partner is None:
        budget.save()
        return budget, None

    if transfer is None:
        # New transfer, or an ordinary budget being converted.
        # An existing ordinary budget retains its ID.
        partner = prepared_partner
    else:
        if transfer.withdrawal_id == transfer.deposit_id:
            raise ValidationError(
                "This transfer incorrectly links a budget to itself."
            )

        partner_id = (
            transfer.deposit_id
            if budget.pk == transfer.withdrawal_id
            else transfer.withdrawal_id
        )

        partner = _get_existing_budget(partner_id)
        partner_link = get_budget_transfer(partner_id)

        if partner_link is None or partner_link.pk != transfer.pk:
            raise ValidationError(
                "The matching budget has inconsistent transfer links."
            )

        for field in (
            "account_id",
            "category_id",
            "due_date",
            "amount",
            "type",
            "notes",
        ):
            setattr(
                partner,
                field,
                getattr(prepared_partner, field),
            )

    partner.updated_at = now
    partner.full_clean()

    budget.save()
    partner.save()

    withdrawal = budget if budget.amount < 0 else partner
    deposit = partner if budget.amount < 0 else budget

    if transfer is None:
        transfer, _ = link_existing_transfer(
            withdrawal.pk,
            deposit.pk,
        )
    else:
        # If the entered amount changes sign, switch the roles.
        transfer.withdrawal = withdrawal
        transfer.deposit = deposit
        transfer.save()

    return budget, transfer


@transaction.atomic
def delete_budget_with_transfer(budget_id):
    """
    Delete an ordinary budget or both sides of a linked transfer.

    Returns a tuple of deleted Budget IDs.
    """
    _lock_budget_operations()

    budget = _get_existing_budget(budget_id)
    transfer = get_budget_transfer(budget_id)

    if transfer is None:
        if _has_transfer_category(budget):
            raise ValidationError(
                "Link this existing transfer to its matching "
                "budget before deleting it."
            )

        deleted_ids = (budget.pk,)
        budget.delete()
        return deleted_ids

    if transfer.withdrawal_id == transfer.deposit_id:
        raise ValidationError(
            "This transfer incorrectly links a budget to itself."
        )

    deleted_ids = (
        transfer.withdrawal_id,
        transfer.deposit_id,
    )

    for member_id in deleted_ids:
        member_link = get_budget_transfer(member_id)

        if member_link is None or member_link.pk != transfer.pk:
            raise ValidationError(
                "The transfer has inconsistent budget membership."
            )

    # Remove the protecting relationship first, then both budgets.
    # The transaction restores everything if deletion fails.
    transfer.delete()

    Budget.objects.filter(
        pk__in=deleted_ids
    ).delete()

    return deleted_ids
