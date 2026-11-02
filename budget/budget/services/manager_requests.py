# budget/services/manager_requests.py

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

    if manager_view not in ("budgets", "balance"):
        manager_view = "budgets"

    return manager_view

def get_selected(request):
    return {
        "selected_scheme": request.GET.get("scheme"),
        "selected_period": request.GET.get("period"),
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

def get_filtering(request):
    instance = get_manager_instance(request)
    instances = request.session.get("manager_settings_by_instance", {})
    saved = instances.get(instance, {})
    return {
        "accounts_with_budgets_only": saved.get(
            "accounts_with_budgets_only", True
        ),
        "category_match": saved.get("category_match", ""),
        "types": saved.get("types", ["P", "T"]),
        "account_ids": saved.get("account_ids", None),
        "include_closed_dates": saved.get("include_closed_dates", False),
        "include_future": saved.get("include_future", True),
        "phantoms": saved.get("phantoms", "all"),
        "sticky_selector": saved.get("sticky_selector", True),
        "sticky_headings": saved.get("sticky_headings", True),
    }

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
    }
    
    for key, value in request.GET.items():
        if key not in expected_keys:
            other[key] = value
            
    return other
