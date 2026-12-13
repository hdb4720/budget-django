# budget/services/manager_requests.py

from calendar import monthrange
from copy import deepcopy
from datetime import date

from django.utils import timezone
from django.utils.dateparse import parse_date

from budget.models import (
    BudgetManagerConfiguration,
    default_manager_settings,
)


def get_manager_configuration(request):
    if not hasattr(request, "_manager_configuration"):
        request._manager_configuration = (
            BudgetManagerConfiguration.objects
            .filter(user=request.user)
            .first()
        )

    return request._manager_configuration

def get_manager_requests(request):
    return {
        "respond_to": request.GET.get("respond_to", "full"),
        "manager_view": get_manager_view(request),
        "selected": get_selected(request),
        "sorting": get_sorting(request),
        "filtering": get_filtering(request),
        "manager_modal": get_manager_modal(request),
        "other": get_manager_other(request),
    }

def get_manager_view(request):
    manager_view = request.GET.get(
        "manager_view",
        request.session.get("manager_view", "budgets"),
    )

    if manager_view not in ("budgets", "balance", "transactions"):
        manager_view = "budgets"

    return manager_view

def get_selected(request):
    selected_scheme = request.GET.get("scheme")
    selected_period = request.GET.get("period")

    if not selected_scheme and not selected_period:
        configuration = get_manager_configuration(request)

        if configuration is not None:
            selected_scheme = configuration.default_scheme_id

    return {
        "selected_scheme": selected_scheme,
        "selected_period": selected_period,
        "selected_date": request.GET.get("selected_date"),
    }

def get_sorting(request):
    saved = request.session.get("manager_sorting", {})

    return {
        "sort_field": request.GET.get(
            "sort_field",
            saved.get("sort_field", "due_date"),
        ),
        "sort_direction": request.GET.get(
            "sort_direction",
            saved.get("sort_direction", "asc"),
        ),
    }

def get_manager_instance(request):
    value = (
        request.headers.get("X-Manager-Instance")
        or request.GET.get("manager_instance")
        or ""
    )

    # Accept only identifiers generated in our UUID format.
    from uuid import UUID

    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        return ""

def get_saved_manager_defaults(request):
    defaults = default_manager_settings()
    configuration = get_manager_configuration(request)

    if configuration is not None:
        defaults.update(configuration.default_settings)

    return deepcopy(defaults)

def get_filtering(request):
    instance = get_manager_instance(request)

    instances = dict(
        request.session.get("manager_settings_by_instance", {})
    )

    if instance and instance in instances:
        return deepcopy({
            **default_manager_settings(),
            **instances[instance],
        })

    current = get_saved_manager_defaults(request)

    if instance:
        instances[instance] = current
        request.session["manager_settings_by_instance"] = instances

    return current

def get_manager_modal(request):
    return {
        "manager_period_id": request.GET.get("manager_period_id"),
        "manager_category_id": request.GET.get("manager_category_id"),
        "manager_budget_id": request.GET.get("manager_budget_id"),
    }

def get_manager_other(request):
    other = {}
    expected_keys = {
        "respond_to",
        "manager_view",
        "scheme",
        "period",
        "selected_scheme",
        "selected_period",
        "selected_date",
        "sort_field",
        "sort_direction",
        "manager_period_id",
        "manager_category_id",
        "manager_budget_id",
        "manager_instance",
        "txn_action",
        "txn_account",
        "txn_category",
        "txn_category_match",
        "txn_description_match",
        "txn_memo_match",
        "txn_amount",
        "txn_either_sign",
        "txn_date_mode",
        "txn_date_from",
        "txn_date_to",
        "txn_sort",
        "txn_period",
        "txn_budget",
    }

    for key, value in request.GET.items():
        if key not in expected_keys:
            other[key] = value

    return other

def get_transaction_filters(
    request,
    selector,
    starting_context=None
):
    defaults = {
        "account_id": "",
        "category_id": "",
        "start_date": selector["period"].start_date.isoformat(),
        "end_date": selector["period"].end_date.isoformat(),
        "category_match": "",
        "description_match": "",
        "memo_match": "",
        "amount": "",
        "either_sign": False,
        "date_mode": "period",
        "date_from": "",
        "date_to": "",
        "date_error": "",
        "sort_field": "date",
        "sort_direction": "asc",
        "category_exact_name": "",
    }

    instance = get_manager_instance(request)

    instances = dict(
        request.session.get("transaction_reviews_by_instance", {})
    )
    saved = instances.get(instance)

    action = request.GET.get("txn_action", "")

    if (
        saved is None
        or starting_context is not None
        or action == "open"
    ):
        starting = {
            **defaults,
            **(starting_context or {}),
        }
        saved = {
            "starting": starting,
            "current": dict(starting),
        }

    current = {
        **defaults,
        **saved["current"],
    }

    if action == "reset":
        current = {
            **defaults,
            **saved["starting"],
        }

    elif action == "apply":
        current.update({
            "account_id": request.GET.get("txn_account", ""),
            "category_id": (
                current.get("category_id", "")
                if (
                    request.GET.get(
                        "txn_category_match", ""
                    ).strip()
                    == current.get("category_exact_name", "")
                )
                else ""
            ),
            "category_match": request.GET.get(
                "txn_category_match", ""
            ).strip(),
            "description_match": request.GET.get(
                "txn_description_match", ""
            ).strip(),
            "memo_match": request.GET.get(
                "txn_memo_match", ""
            ).strip(),
            "amount": request.GET.get("txn_amount", "").strip(),
            "either_sign": request.GET.get("txn_either_sign") == "1",
        })
        apply_transaction_dates(
            current,
            saved["starting"],
            request.GET,
        )

    elif action == "sort":
        field = request.GET.get("txn_sort", "")

        if field in (
            "date",
            "account",
            "category",
            "description",
            "memo",
            "amount",
        ):
            if (
                field == current["sort_field"]
                and current["sort_direction"] == "asc"
            ):
                direction = "desc"
            else:
                direction = "asc"

            current["sort_field"] = field
            current["sort_direction"] = direction

    if instance:
        instances[instance] = {
            "starting": dict(saved["starting"]),
            "current": current,
        }
        request.session["transaction_reviews_by_instance"] = instances

    return current

def apply_transaction_dates(current, starting, params):
    mode = params.get("txn_date_mode", "period")
    date_from = params.get("txn_date_from", "").strip()
    date_to = params.get("txn_date_to", "").strip()

    current.update({
        "date_mode": mode,
        "date_from": date_from,
        "date_to": date_to,
        "date_error": "",
    })

    today = timezone.localdate()

    try:
        if mode == "period":
            start = parse_date(starting["start_date"])
            end = parse_date(starting["end_date"])

        elif mode == "today":
            start = end = today

        elif mode in ("month", "quarter", "year"):
            if mode == "month":
                first_month = last_month = today.month

            elif mode == "quarter":
                first_month = ((today.month - 1) // 3) * 3 + 1
                last_month = first_month + 2

            else:
                first_month = 1
                last_month = 12

            start = date(today.year, first_month, 1)
            end = date(
                today.year,
                last_month,
                monthrange(today.year, last_month)[1],
            )

        elif mode == "specific":
            start = end = parse_date(date_from)

            if start is None:
                raise ValueError("Choose a specific date.")

        elif mode == "range":
            start = parse_date(date_from)
            end = parse_date(date_to)

            if start is None or end is None:
                raise ValueError("Enter both dates for a custom range.")

            if start > end:
                raise ValueError(
                    "The From date must be on or before the Through date."
                )

        elif mode == "all":
            current["start_date"] = ""
            current["end_date"] = ""
            return

        else:
            raise ValueError("Choose a valid date option.")

        if start is None or end is None:
            raise ValueError("The starting period dates are unavailable.")

        current["start_date"] = start.isoformat()
        current["end_date"] = end.isoformat()

    except ValueError as error:
        current["date_error"] = (
            str(error)
            if mode not in ("specific", "range")
            else (
                "Enter valid dates. For a custom range, the From date "
                "must be on or before the Through date."
            )
        )
