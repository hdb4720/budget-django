# budget/budget/services/manager_context.py

from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import re

from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from django.utils import timezone

from django.db.models import (
    Avg, 
    Min, 
    Max, 
    Sum, 
    OuterRef,
    Subquery,
)

from budget.budget.forms import BudgetForm
from budget.models import (
    Account,
    Category,
    Transaction,
    Budget,
    PeriodSummary
)

from budget.budget.services.budget_manager_classes import (
    BudgetManagerDetailRow,
    BudgetManagerRow,
)

from budget.budget.services.manager_presentation import (
    STATUS_PRESENTATION,
)

from budget.budget.services.budget_constants import (
    ZERO
)

from budget.budget.services.account_balance import (
    build_balances,
)

VALUE_KEYS = {
    "category": lambda row: row.category.casefold(),
    "type": lambda row: (row.type or "").casefold(),
    "account": lambda row: (row.account or "").casefold(),
    "due_date": lambda row: row.due_date,
    "amount": lambda row: row.amount,
    "actual": lambda row: row.actual,
    "difference": lambda row: row.difference,
    "status": lambda row: row.sort_order,
}

SORT_RULES = {
    "category": (
        "category",
    ),
    "type": (
        "type",
        "due_date",
        "category",
    ),
    "account": (
        "account",
        "due_date",
        "category",
    ),
    "due_date": (
        "due_date",
        "type",
        "category",
    ),
    "amount": (
        "amount",
        "category",
    ),
    "actual": (
        "actual",
        "category",
    ),
    "difference": (
        "difference",
        "category",
    ),
    "status": (
        "status",
        "due_date",
        "category",
    ),
}

def filter_details(details, period, filtering, actuals):
    category_match = filtering.get("category_match", "").strip()

    category_pattern = None
    if category_match:
        # Treat everything literally except % (any characters)
        # and _ (one character), following SQL LIKE conventions.
        expression = "".join(
            ".*" if character == "%"
            else "." if character == "_"
            else re.escape(character)
            for character in category_match
        )
        category_pattern = re.compile(
            expression,
            flags=re.IGNORECASE | re.DOTALL,
        )

    selected_types = set(filtering.get("types", ["P", "T"]))

    selected_accounts = filtering.get("account_ids")
    if selected_accounts is not None:
        selected_accounts = {
            str(account_id)
            for account_id in selected_accounts
        }

    include_future = filtering.get("include_future", True)

    phantom_mode = filtering.get("phantoms", "all")

    active_categories = {
        actual["category_id"]
        for actual in actuals
    }

    filtered = {}

    for key, group in details.items():
        matching_details = []

        for detail in group:
            if detail.budget_id in (None, 0):
                if phantom_mode == "none":
                    continue

                if (
                    phantom_mode == "active"
                    and detail.category_id not in active_categories
                ):
                    continue

            if (
                category_pattern is not None
                and category_pattern.fullmatch(detail.category or "") is None
            ):
                continue

            if detail.type not in selected_types:
                continue

            account_key = (
                str(detail.account_id)
                if detail.account_id is not None
                else "unassigned"
            )

            if (
                selected_accounts is not None
                and account_key not in selected_accounts
            ):
                continue

            if (
                not include_future
                and detail.due_date is not None
                and detail.due_date > period.end_date
            ):
                continue

            matching_details.append(detail)

        if matching_details:
            filtered[key] = matching_details

    return filtered

def get_manager_context(
    selected,
    sorting,
    filtering,
    transaction_filters=None,
):
    scheme = selected["scheme"]
    period = selected["period"]
    periods = selected["periods"]
    
    accounts = build_accounts()
    categories = build_categories()
    transactions = build_transactions(period.end_date)
    transaction_review = build_transaction_review(
        period,
        transactions,
        accounts,
        categories,
        transaction_filters or {},
    )    
    summaries = build_summaries(scheme)
    histories = build_histories(period, transactions)
    period_histories = build_period_histories(summaries)
    actuals = build_actuals(period,transactions)
    budgets = build_budgets(period, periods)
    phantoms = build_phantoms(budgets,transactions)

    details = build_details(period, budgets, phantoms, actuals)

    details = filter_details(
        details,
        period,
        filtering,
        actuals,
    )

    balances = build_balances(
        accounts,
        transactions,
        details,
    )
    
    if not filtering.get("include_closed_dates", False):
        for account_group in balances:
            account_group["due_dates"] = [
                date_group
                for date_group in account_group["due_dates"]
                if any(
                    budget["difference"] != ZERO
                    for type_group in date_group["types"]
                    for budget in type_group["budgets"]
                )
            ]
            
    # Hide completed dates only after all balances are calculated.

    if filtering.get("accounts_with_budgets_only", True):
        balances = [
            group
            for group in balances
            if group["due_dates"]
        ]

    # Balance building seeds every account. Hide deselected account cards
    # after calculating balances from the complete transaction history.
    selected_accounts = filtering.get("account_ids")
    if selected_accounts is not None:
        selected_accounts = {
            str(account_id)
            for account_id in selected_accounts
        }

        balances = [
            group
            for group in balances
            if (
                str(group["account_id"])
                if group["account_id"] is not None
                else "unassigned"
            ) in selected_accounts
        ]

    manager = build_manager(
        details,
        period,
        histories,
        period_histories,
        actuals,
    )

    filter_options = build_filter_options(manager)
    manager = manager_sort(manager, sorting)
    
    return {
        "selected": selected,
        "sorting": sorting,
        "filtering": filtering,
        "filter_options": filter_options,
        "accounts": accounts,
        "categories": categories,
        "transactions": transactions,
        "transaction_review": transaction_review,        
        "summaries": summaries,
        "histories": histories,
        "period_histories": period_histories,
        "actuals": actuals,
        "budgets": budgets,
        "balances": balances,
        "phantoms": phantoms,
        "details": details,
        "manager": manager,
    }

def build_accounts():
    return Account.objects.order_by("short_name")
    
def build_categories():
    return Category.objects.order_by("full_path")
    
def build_transactions(thru_date):
    return (
        Transaction.objects.select_related("category", "account")
    )

def transaction_pattern(value):
    if not value:
        return None

    expression = "".join(
        ".*" if character == "%"
        else "." if character == "_"
        else re.escape(character)
        for character in value
    )

    return re.compile(
        expression,
        flags=re.IGNORECASE | re.DOTALL,
    )

def build_transaction_review(
    period,
    transactions,
    accounts,
    categories,
    filters,
):
    account_id = filters.get("account_id", "")
    category_id = filters.get("category_id", "")

    category_match = filters.get("category_match", "")
    description_match = filters.get("description_match", "")
    memo_match = filters.get("memo_match", "")
    amount_text = filters.get("amount", "")
    either_sign = filters.get("either_sign", False)

    date_mode = filters.get("date_mode", "period")
    date_from = filters.get("date_from", "")
    date_to = filters.get("date_to", "")
    date_error = filters.get("date_error", "")

    if date_mode == "all":
        start_date = None
        end_date = None
    else:
        start_date = (
            parse_date(filters.get("start_date", ""))
            or period.start_date
        )
        end_date = (
            parse_date(filters.get("end_date", ""))
            or period.end_date
        )

    valid_accounts = {
        str(account.id)
        for account in accounts
    }
    valid_categories = {
        str(category.id)
        for category in categories
    }

    errors = []

    if date_error:
        errors.append(date_error)

    if account_id and account_id not in valid_accounts:
        errors.append("The selected account is not valid.")

    if (
        category_id
        and category_id != "uncategorized"
        and category_id not in valid_categories
    ):
        errors.append("The selected category is not valid.")

    amount = None

    if amount_text:
        try:
            amount = Decimal(amount_text)

            if (
                not amount.is_finite()
                or abs(amount) > Decimal("99999999.99")
                or amount != amount.quantize(Decimal("0.01"))
            ):
                raise ValueError

        except (InvalidOperation, ValueError):
            errors.append(
                "Enter an amount within 99,999,999.99 of zero, "
                "with no more than two decimal places."
            )

    matching = transactions.all()

    if start_date is not None:
        matching = matching.filter(trn_date__gte=start_date)

    if end_date is not None:
        matching = matching.filter(trn_date__lte=end_date)

    if errors:
        matching = matching.none()

    else:
        if account_id:
            matching = matching.filter(account_id=account_id)

        if category_id == "uncategorized":
            matching = matching.filter(category_id__isnull=True)
        elif category_id:
            matching = matching.filter(category_id=category_id)

        if amount is not None:
            if either_sign:
                matching = matching.filter(
                    amount__in=(amount, -amount)
                )
            else:
                matching = matching.filter(amount=amount)

    category_pattern = (
        None
        if category_id
        else transaction_pattern(category_match)
    )

    description_pattern = transaction_pattern(description_match)
    memo_pattern = transaction_pattern(memo_match)

    rows = []

    for transaction in matching.order_by(
        "trn_date",
        "account__short_name",
        "id",
    ):
        category_name = (
            transaction.category.full_path
            if transaction.category_id is not None
            else "Uncategorized"
        )

        if (
            category_pattern is not None
            and category_pattern.fullmatch(category_name) is None
        ):
            continue

        if (
            description_pattern is not None
            and description_pattern.fullmatch(
                transaction.description
            ) is None
        ):
            continue

        if (
            memo_pattern is not None
            and memo_pattern.fullmatch(transaction.memo or "") is None
        ):
            continue

        rows.append(transaction)

    sort_keys = {
        "date": lambda transaction: transaction.trn_date,
        "account": lambda transaction: str(
            transaction.account
        ).casefold(),
        "category": lambda transaction: (
            transaction.category.full_path
            if transaction.category_id is not None
            else "Uncategorized"
        ).casefold(),
        "description": lambda transaction: (
            transaction.description or ""
        ).casefold(),
        "memo": lambda transaction: (
            transaction.memo or ""
        ).casefold(),
        "amount": lambda transaction: transaction.amount,
    }

    sort_field = filters.get("sort_field", "date")
    if sort_field not in sort_keys:
        sort_field = "date"

    sort_direction = filters.get("sort_direction", "asc")
    if sort_direction not in ("asc", "desc"):
        sort_direction = "asc"

    rows.sort(
        key=sort_keys[sort_field],
        reverse=sort_direction == "desc",
    )

    columns = []

    for field, label in (
        ("date", "Date"),
        ("account", "Account"),
        ("category", "Category"),
        ("description", "Description"),
        ("memo", "Memo"),
        ("amount", "Amount"),
    ):
        active = field == sort_field

        columns.append({
            "field": field,
            "label": label,
            "active": active,
            "indicator": (
                "▲" if sort_direction == "asc" else "▼"
            ) if active else "",
            "aria_sort": (
                "ascending"
                if sort_direction == "asc"
                else "descending"
            ) if active else "none",
        })

    return {
        "rows": rows,
        "count": len(rows),
        "total": sum(
            (transaction.amount for transaction in rows),
            ZERO,
        ),
        "start_date": start_date,
        "end_date": end_date,
        "account_id": account_id,
        "category_id": category_id,
        "category_match": category_match,
        "description_match": description_match,
        "memo_match": memo_match,
        "amount": amount_text,
        "either_sign": either_sign,
        "errors": errors,
        "date_mode": date_mode,
        "date_from": date_from,
        "date_to": date_to,
        "sort_field": sort_field,
        "sort_direction": sort_direction,
        "columns": columns,
        "category_exact": bool(category_id),
    }

def build_summaries(scheme):
    summaries = (
        PeriodSummary.objects
        .exclude(full_path__startswith="[")
        .filter(
            scheme_id=scheme.id,
        )
    )
            
    return summaries

def build_histories(period, transactions):
    histories_qs = (
        transactions
        .values(
            "category_id",
            "category__full_path",
        )
        .annotate(
            min_amount=Min("amount"),
            max_amount=Max("amount"),
            avg_amount=Avg("amount"),
            last_date=Max("trn_date"),
        )
        .filter(trn_date__lte=period.end_date)
        .order_by("category_id")
    )
    
    histories = {
        row["category_id"]: row
        for row in histories_qs
    }
    
    dated_qs = transactions.values(
        "category_id", 
        "trn_date"
    ).annotate (
        amount=Sum("amount")
    ).filter(
        trn_date__lte=period.end_date
    ).order_by (
        "category_id",
        "trn_date"
    )

    dated = {}
    for row in dated_qs:
        dated.setdefault(row["category_id"], {})[row["trn_date"]] = row["amount"]

    for key in histories:
        category_id = histories[key]["category_id"]
        last_date = histories[key]["last_date"]
        last_amount = dated[category_id][last_date]
        histories[key]["last_amount"] = last_amount

    return histories

def build_period_histories(summaries):
    period_histories_qs = (
        summaries
        .values(
            "category_id",
            "full_path",
        )
        .annotate(
            min_amount=Min("amount"),
            max_amount=Max("amount"),
            avg_amount=Avg("amount"),
            last_date=Max("period_end"),
        )
        .order_by("category_id")
    )
    
    period_histories = {
        row["category_id"]: row
        for row in period_histories_qs
    }
    
    dated_qs = summaries.values(
        "category_id", 
        "period_end"
    ).annotate (
        amount=Sum("amount")
    ).order_by (
        "category_id",
        "period_end"
    )

    dated = {}
    for row in dated_qs:
        dated.setdefault(row["category_id"], {})[row["period_end"]] = row["amount"]

    for key in period_histories:
        category_id = period_histories[key]["category_id"]
        last_date = period_histories[key]["last_date"]
        last_amount = dated[category_id][last_date]
        period_histories[key]["last_amount"] = last_amount

    return period_histories

def build_actuals(period, transactions):
    actuals = (
        transactions
        .filter(
            trn_date__gte=period.start_date,
            trn_date__lte=period.end_date,
        )
        .values(
            "account_id",
            "category_id",
            "trn_date",
            "seq",
            "id",
            "amount",
        )
        .order_by(
            "account_id",
            "category_id",
            "trn_date",
            "seq",
            "id",
        )
    )

    for actual in actuals:
        actual["allocated"] = ZERO

    return list(actuals)

def build_budgets(period, periods):
    today = timezone.localdate()
    
    matching_period = (
        periods.filter(
            start_date__lte=OuterRef("due_date"),
            end_date__gte=OuterRef("due_date"),
        )
        .order_by("start_date")
        .values("id")[:1]
    )    
    
    budgets = Budget.objects.filter(
        due_date__gte=period.start_date,
    )

    if period.end_date < today:
        budgets = budgets.filter(
            due_date__lte=period.end_date,
        )

    return (
        budgets
        .annotate(
            period_id=Subquery(matching_period),
        )
        .select_related("category", "account")
    )
    
    return budgets    

def build_phantoms(budgets, transactions):
    phantoms = Category.objects.exclude(
        id__in=budgets.values("category_id")
    ).filter(
        id__in=transactions.values("category_id")
    )

    return phantoms

def build_details(period, budgets, phantoms, actuals):
    details = defaultdict(list)
    for budget in budgets:
        detail = BudgetManagerDetailRow()

        detail.period_id = budget.period_id
        detail.category_id = budget.category.id

        detail.budget_id = budget.id
        detail.account_id = budget.account_id

        detail.type = budget.type
        detail.due_date = budget.due_date
        detail.amount = budget.amount
        
        detail.actual = ZERO
        detail.difference = detail.amount - detail.actual

        detail.notes = budget.notes

        detail.category = budget.category.full_path
        if budget.account_id:
            detail.account = budget.account.short_name

        if period.start_date <= detail.due_date <= period.end_date:
            category_actuals = [
                actual
                for actual in actuals
                if actual["category_id"] == detail.category_id
            ]        
            category_actuals.sort(
                key=lambda actual: (
                    actual["trn_date"],
                    actual["amount"],
                    actual["seq"],
                    actual["id"]
                )
            )
            for actual in category_actuals:
                open_detail = detail.amount - detail.actual
                open_actual = actual["amount"] - actual["allocated"]
                if open_detail * detail.direction >= open_actual * detail.direction:
                    detail.actual += open_actual
                    actual["allocated"] += open_actual
                else:
                    detail.actual += open_detail
                    actual["allocated"] += open_detail
                detail.difference = detail.amount - detail.actual

        details[detail.key].append(detail)

    phantom_actuals = defaultdict(lambda: ZERO)

    for actual in actuals:
        phantom_actuals[actual["category_id"]] += actual["amount"]

    for category in phantoms:
        detail = BudgetManagerDetailRow()

        detail.period_id = period.id
        detail.category_id = category.id
        
        detail.budget_id = 0
        detail.account_id = None

        detail.type = "T"
        detail.due_date = None
        detail.amount = ZERO
        detail.actual = phantom_actuals[category.id]
        detail.difference = detail.amount - detail.actual

        detail.category = category.full_path

        details[detail.key].append(detail)

    return details

def build_manager(details, period, histories, period_histories, actuals):
    manager = []
    for key, group in details.items():
        period_id, category_id = key

        row = BudgetManagerRow()
        row.period_id = period_id
        row.category_id = category_id
        row.details = group
        
        row.due_date = None
        row.amount = ZERO
        row.actual = ZERO
        row.difference = ZERO

        assign_category(row)
        assign_account(row)
        assign_type(row)
        assign_detail(row)

        assign_history(row, histories, period_histories)
        assign_status(row, period)
        assign_presentation(row)
        
        manager.append(row)

    return manager    

def assign_category(row):
    row.category = row.details[0].category

def assign_account(row):
    if row.budget_count == 1:
        row.account_id = row.details[0].account_id
        row.account = row.details[0].account
    else:
        account_ids = {
            detail.account_id
            for detail in row.details
        }

        if len(account_ids) == 1:
            row.account_id = next(iter(account_ids))
            row.account = row.details[0].account
        else:
            row.account_id = None
            row.account = "Mixed"
        
def assign_type(row):
    if row.budget_count == 1:
        row.type = row.details[0].type
    else:
        types = {
            detail.type
            for detail in row.details
        }

        if len(types) == 1:
            row.type = next(iter(types))
        else:
            row.type = "Mixed"

def assign_detail(row):
    for detail in row.details:
        if row.difference == ZERO:
            row.due_date = detail.due_date
            row.actual += detail.actual
        row.amount += detail.amount
        row.difference += detail.difference

def assign_status(row, period):
    # Status        Definition
    # ============= ====================================================================================
    # incomplete    The row has an assigned due date but its budget amount is zero.
    # active        The row budget amount is zero, but its actual amount is not zero.   
    # met           Actual equals the nonzero consolidated budget.
    # due_today     The row remains underfilled and its assigned due date is today.
    # overdue       The row remains underfilled and its assigned due date is before today.
    # pending       The row remains underfilled, is not overdue, and has no payment or receipt activity.
    # partial       The row remains underfilled, is not overdue, and has some payment or receipt activity.
    # overfilled    The row is overfilled, more paid then budgetted for
    # other         An unexpected condition not covered by the defined rules; retained as a diagnostic fallback.
    # future        The assigned due date is current period.
    
    as_of_date = timezone.localdate()
    current_position = ((row.amount - row.actual) * row.direction)
    
    if row.is_phantom:
        if row.actual != 0:
            row.status = "Active"
        else:
            row.status = "Unbudgeted"
    elif row.period_id != period.id:
        row.status = "Future"
    else:
        if row.amount == 0:
            if row.actual == 0:
                row.status = "Incomplete"
            else:
                row.status = "Active"
        else:
            if row.type == "P":
                if current_position == 0: # Budget met
                    row.status = "Met"
                elif current_position > 0: # Budget still open
                    if row.due_date == as_of_date: 
                        row.status = "Due Today"
                    elif row.due_date < as_of_date:
                        row.status = "Overdue"
                    elif row.due_date > as_of_date:
                        if row.actual == 0:
                            row.status = "Pending"
                        elif row.actual != 0:
                            row.status = "Partial"
                elif current_position < 0: # Budget exceeded
                    row.status = "Overfilled"
            else:
                if current_position == ZERO:
                    row.status = "Budget Used"
                elif current_position < ZERO:
                    row.status = "Overfilled"
                else:  # Transient budget still has funds available
                    if row.actual == ZERO:
                        row.status = "Available"
                    elif row.due_date <= as_of_date:
                        row.status = "On Track"
                    else:
                        row.status = "Watch"        
    return row

def assign_presentation(row):
    row.css_class = row.status.lower().replace(" ", "-")
    row.icon = STATUS_PRESENTATION.get(row.status, {}).get("icon", "fa-circle-question")
    row.label = STATUS_PRESENTATION.get(row.status, {}).get("label", "Other")
    row.sort_order = STATUS_PRESENTATION.get(row.status, {}).get("sort_order", 999)

def assign_history(row, histories, period_histories):
    if (row.type or "").upper() == "T":
        history = period_histories.get(row.category_id)
    else:
        history = histories.get(row.category_id)

    if history is not None:
        row.min_amount = history["min_amount"]
        row.max_amount = history["max_amount"]
        row.avg_amount = history["avg_amount"]
        row.last_amount = history["last_amount"]
        row.last_date = history["last_date"]
    else:
        row.min_amount = ZERO
        row.max_amount = ZERO
        row.avg_amount = ZERO
        row.last_amount = ZERO
        row.last_date = None

def build_filter_options(manager):
    categories = {}

    for row in manager:
        categories[row.category_id] = row.category

    category_options = [
        {
            "category_id": category_id,
            "category": category,
        }
        for category_id, category in categories.items()
    ]

    category_options.sort(
        key=lambda option: option["category"].casefold()
    )
    
    types = set()
    for row in manager:
        if row.type:
            types.add(row.type)

    type_options = sorted(
        types,
        key=str.casefold,
    )

    statuses = set()
    for row in manager:
        if row.status:
            statuses.add(row.status)

    status_options = sorted(
        statuses,
        key=str.casefold,
    )

    return {
        "categories": category_options,
        "types": type_options,
        "statuses": status_options,
    }
        
def manager_filter(manager, filtering):
    filtered_manager = manager
    
    return filtered_manager

def manager_sort(manager, sorting):
    sort_field = sorting["sort_field"]
    if sort_field not in VALUE_KEYS:
        sort_field = "due_date"
        sorting["sort_field"] = sort_field

        
    sort_direction = sorting["sort_direction"]
    if sort_direction not in ("asc", "desc"):
        sort_direction = "asc"
        sorting["sort_direction"] = sort_direction

    fields = SORT_RULES[sort_field]
    sorted_manager = list(manager)

    # Apply secondary fields from lowest to highest priority.
    for field in reversed(fields[1:]):
        if field != "due_date":
            sorted_manager.sort(
                key=VALUE_KEYS[field]
            )
        else:
            sorted_manager.sort(
                key=lambda item: (
                    item.due_date is None,
                    item.due_date or date.max,
                ),
            )

    # Apply the primary field last, in the requested direction.
    primary_field = fields[0]
    if primary_field != "due_date":
        sorted_manager.sort(
            key=VALUE_KEYS[primary_field],
            reverse=(sort_direction == "desc"),
        )
    else:    
        if sort_direction == "desc":
            sorted_manager.sort(
                key=lambda item: (
                    item.due_date is not None,
                    item.due_date or date.min,
                ),
                reverse=True,
            )
        else:
            sorted_manager.sort(
                key=lambda item: (
                    item.due_date is None,
                    item.due_date or date.max,
                ),
            )    

    return sorted_manager

