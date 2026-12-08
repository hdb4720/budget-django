# budget/budget/views_manager.py

from urllib.parse import urlencode

from django.contrib import admin, messages
from django.contrib.auth.views import redirect_to_login
from django.http import (
    Http404, 
    HttpResponse, 
    HttpResponseForbidden
)
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views import View

from budget.budget.forms import BudgetForm
from budget.models import (
    Account,
    Category,
    Budget,
    Period,
)

from budget.period.period_selector import get_period_selector
from budget.budget.services.manager_context import get_manager_context
from budget.budget.services.manager_detail_row import get_detail_row
from budget.budget.services.manager_requests import (
    get_manager_requests,
    get_manager_instance,
    get_transaction_filters,
)
from budget.budget.services.tools.sandbox import sandbox


class BudgetManagerView(View):
    template_name = "budget/manager/manager.html"

    def dispatch(self, request, *args, **kwargs):
        if admin.site.has_permission(request):
            return super().dispatch(request, *args, **kwargs)

        if request.user.is_authenticated:
            return HttpResponseForbidden(
                "Budget Manager requires an active staff account."
            )

        # Return to the full Manager page after login,
        # rather than to a modal or table fragment.
        query = request.GET.copy()

        for key in (
            "respond_to",
            "manager_period_id",
            "manager_category_id",
            "manager_budget_id",
        ):
            query.pop(key, None)

        return_url = reverse("budget-manager")
        if query:
            return_url = f"{return_url}?{query.urlencode()}"

        login_response = redirect_to_login(
            return_url,
            login_url=reverse("admin:login"),
        )

        if request.headers.get("HX-Request") == "true":
            response = HttpResponse(status=200)
            response["HX-Redirect"] = login_response.url
            return response

        return login_response

    def get(self, request):
        manager_requests = get_manager_requests(request)
        respond_to = manager_requests["respond_to"]
        selector = get_period_selector(manager_requests["selected"])
        
        self._sync_backdate_selection(
            request,
            selector["scheme"].id,
            selector["period"].id,
        )
        
        transaction_filters = None
        if (
            manager_requests["manager_view"] == "transactions"
            and respond_to in ("full", "display")
        ):
            starting_context = None
            if request.GET.get("txn_action") == "start":
                starting_context = {}

                budget_id = request.GET.get("txn_budget", "")
                account_id = request.GET.get("txn_account", "")

                if budget_id:
                    # Budget detail: category and the budget's period,
                    # across all transaction accounts.
                    budget = get_object_or_404(
                        Budget.objects.select_related("category"),
                        pk=budget_id,
                    )

                    transaction_period = get_object_or_404(
                        Period,
                        scheme_id=selector["scheme"].id,
                        start_date__lte=budget.due_date,
                        end_date__gte=budget.due_date,
                    )

                    category = budget.category

                    starting_context.update({
                        "category_id": str(category.id),
                        "category_match": category.full_path,
                        "category_exact_name": category.full_path,
                    })

                elif account_id:
                    # Date subtotal: account and selected period.
                    account = get_object_or_404(
                        Account,
                        pk=account_id,
                    )

                    transaction_period = selector["period"]

                    starting_context["account_id"] = str(account.id)

                else:
                    # Existing Budget Manager category Actual link.
                    category = get_object_or_404(
                        Category,
                        pk=request.GET.get("txn_category"),
                    )

                    transaction_period = get_object_or_404(
                        Period,
                        pk=request.GET.get("txn_period"),
                        scheme_id=selector["scheme"].id,
                    )

                    starting_context.update({
                        "category_id": str(category.id),
                        "category_match": category.full_path,
                        "category_exact_name": category.full_path,
                    })

                starting_context.update({
                    "start_date": (
                        transaction_period.start_date.isoformat()
                    ),
                    "end_date": (
                        transaction_period.end_date.isoformat()
                    ),
                })
 
            transaction_filters = get_transaction_filters(
                request,
                selector,
                starting_context=starting_context,
            )

        manager_context = get_manager_context(
            selector,
            manager_requests["sorting"],
            manager_requests["filtering"],
            transaction_filters=transaction_filters,
        )

        if respond_to in ("full", "display", "table"):
            request.session["manager_sorting"] = dict(
                manager_requests["sorting"]
            )
            request.session["manager_view"] = (
                manager_requests["manager_view"]
            )
        
        manager_modal_return = {}
        if respond_to == "details":
            manager_modal_return = get_detail_row(
                respond_to,
                manager_requests["manager_modal"],
                manager_context["manager"],
            )

            manager_details = manager_modal_return["manager_details"]
            if len(manager_details) == 1:
                manager_modal = {
                    **manager_requests["manager_modal"],
                    "manager_budget_id": manager_details[0].budget_id,
                }
                respond_to = "selection"
                manager_requests["respond_to"] = respond_to
                manager_requests["manager_modal"] = manager_modal
                manager_modal_return = get_detail_row(
                    respond_to,
                    manager_modal,
                    manager_context["manager"],
                )
                
        elif respond_to == "selection":
            manager_modal_return = get_detail_row(
                respond_to,
                manager_requests["manager_modal"],
                manager_context["manager"],
            )

        manager_return_query = urlencode({
            "scheme": selector["scheme"].id,
            "period": selector["period"].id,
            "selected_date": (
                selector["selected_date"].isoformat()
                if selector["selected_date"]
                else ""
            ),
            "manager_view": manager_requests["manager_view"],
            "sort_field": manager_requests["sorting"]["sort_field"],
            "sort_direction": manager_requests["sorting"]["sort_direction"],
            "manager_instance": get_manager_instance(request),
        })

        manager_return_url = (
            f"{reverse('budget-manager')}?{manager_return_query}"
        )

        importer_url = (
            f"{reverse('transaction_import')}?"
            f"{urlencode({'next': manager_return_url})}"
        )

        context = {
            **selector,
            **manager_context,
            **manager_requests,
            **manager_modal_return,
            "importer_url": importer_url,
        }
        
        # breakpoint()
        # # Sandbox
        # sandbox(context)
        

        if respond_to == "settings":
            return render(
                request,
                "budget/manager/_settings_modal.html",
                context,
            )

        if respond_to == "display":
            response = render(
                request,
                "budget/manager/_display.html",
                context,
            )
            
            query_string = urlencode({
                "scheme": selector["scheme"].id,
                "period": selector["period"].id,
                "selected_date": (
                    selector["selected_date"].strftime("%Y-%m-%d")
                    if selector["selected_date"]
                    else ""
                ),
                "manager_view": manager_requests["manager_view"],
                "manager_instance": get_manager_instance(request),
                "sort_field": manager_requests["sorting"]["sort_field"],
                "sort_direction": manager_requests["sorting"]["sort_direction"],
            })
            
            response["HX-Push-Url"] = (
                f"{reverse('budget-manager')}?{query_string}"
            )
            
            return response

        elif respond_to == "selector":
            return render(request, "period/_selector.html", context)
        
        elif respond_to == "table":
            return render(request, "budget/manager/_table.html", context)
        
        elif respond_to == "details":
            return render(request, "budget/manager/_details_modal.html", context)
        
        elif respond_to == "selection":
            return render(request, "budget/manager/_selection_modal.html", context)
        
        else:
            return render(request, self.template_name, context)

    def post(self, request):

        if request.POST.get("action") == "settings":
            return self._save_settings(request)

        try:
            manager_budget_id = int(
                request.POST.get("manager_budget_id")
            )
        except (TypeError, ValueError):
            raise Http404("Invalid budget identifier.")
        
        action = request.POST.get("action")
        if action == "delete":
            if manager_budget_id == 0:
                return HttpResponse(
                    "A phantom budget cannot be deleted.",
                    status=400,
                )
            budget = get_object_or_404(
                Budget,
                id=manager_budget_id,
            )
            deleted_budget_id = budget.id
            budget.delete()
            messages.success(
                request,
                f"Budget {deleted_budget_id} deleted successfully.",
            )
            return self._redirect_to_manager(request)
        
        if action == "create":
            budget = None
        
        elif action == "update":
            if manager_budget_id == 0:
                raise Http404(
                    "A phantom budget cannot be updated."
                )
        
            budget = get_object_or_404(
                Budget,
                id=manager_budget_id,
            )
        
        else:
            return HttpResponse(
                "Invalid budget action.",
                status=400,
            )
        
        original_due_date = budget.due_date if budget else None
        
        budget_form = BudgetForm(
            request.POST,
            instance=budget,
        )
        if not budget_form.is_valid():
            print("=" * 50)
            print("Budget form is invalid")
            print(budget_form.errors)

            context = self._selection_context(request, budget_form)

            return render(
                request,
                "budget/manager/_selection_modal.html",
                context,
            )

        selection = self._sync_backdate_selection(
            request,
            request.POST.get("scheme", ""),
            request.POST.get("period", ""),
        )
        
        warning_suppressed = (
            request.session.get("backdate_warning_exemption")
            == selection
        )
        
        due_date = budget_form.cleaned_data["due_date"]
        
        is_backdated = (
            due_date is not None
            and due_date < timezone.localdate()
        )
        
        date_needs_warning = (
            action == "create"
            or due_date != original_due_date
        )
        
        confirmed_date = request.POST.get("confirmed_backdate", "")
        
        backdate_confirmed = (
            due_date is not None
            and confirmed_date == due_date.isoformat()
        )
        if (
            is_backdated
            and date_needs_warning
            and not backdate_confirmed
            and not warning_suppressed
        ):
            context = self._selection_context(request, budget_form)

            context.update({
                "backdate_warning": True,
                "backdate_action": action,
                "backdate_due_date": due_date,
            })

            return render(
                request,
                "budget/manager/_selection_modal.html",
                context,
            )

        saved_budget = budget_form.save()
        if (
            is_backdated
            and date_needs_warning
            and backdate_confirmed
            and request.POST.get("suppress_backdate_warning") == "yes"
        ):
            request.session["backdate_warning_exemption"] = selection
        
        operation = "created" if action == "create" else "updated"
        
        messages.success(
            request,
            f"Budget {saved_budget.id} {operation} successfully. "
            f"Due date: {saved_budget.due_date:%m/%d/%Y}."
            if saved_budget.due_date
            else f"Budget {saved_budget.id} {operation} successfully.",
        )
        
        print("=" * 50)
        print(
            f"Saved Budget {saved_budget.id}: "
            f"{saved_budget.category.full_path}, "
            f"{saved_budget.type}, "
            f"{saved_budget.amount}, "
            f"{saved_budget.due_date}"
        )
        return self._redirect_to_manager(
            request,
            saved_budget_id=saved_budget.id,
        )

    def _redirect_to_manager(self, request, saved_budget_id=None):
        sorting = request.session.get("manager_sorting", {})

        query_string = urlencode({
            "scheme": request.POST.get("scheme", ""),
            "period": request.POST.get("period", ""),
            "selected_date": request.POST.get("selected_date", ""),
            "manager_view": request.session.get(
                "manager_view", "budgets"
            ),
            "manager_instance": get_manager_instance(request),
            "sort_field": sorting.get("sort_field", "due_date"),
            "sort_direction": sorting.get("sort_direction", "asc"),
            "restore_row": "1",
            "saved_budget_id": saved_budget_id or "",
        })

        response = HttpResponse(status=200)
        response["HX-Redirect"] = (
            f"{reverse('budget-manager')}?{query_string}"
        )

        return response

    def _sync_backdate_selection(self, request, scheme_id, period_id):
        selection = {
            "scheme_id": str(scheme_id),
            "period_id": str(period_id),
        }

        previous = request.session.get("backdate_selection")

        if previous != selection:
            request.session.pop("backdate_warning_exemption", None)
            request.session["backdate_selection"] = selection

        return selection    

    def _selection_context(self, request, budget_form):
        selector = get_period_selector({
            "selected_scheme": request.POST.get("scheme"),
            "selected_period": request.POST.get("period"),
            "selected_date": parse_date(request.POST.get("selected_date", "")),
        })

        manager_context = get_manager_context(
            selector,
            {
                "sort_field": None,
                "sort_direction": "asc",
            },
            {},
        )

        modal_context = get_detail_row(
            "selection",
            {
                "manager_period_id": request.POST.get("manager_period_id"),
                "manager_category_id": request.POST.get("manager_category_id"),
                "manager_budget_id": request.POST.get("manager_budget_id"),
            },
            manager_context["manager"],
        )

        return {
            **selector,
            **manager_context,
            **modal_context,
            "budget_form": budget_form,
        }
        

    def _save_settings(self, request):
        valid_account_ids = {
            str(account_id)
            for account_id in Account.objects.values_list("id", flat=True)
        }
        valid_account_ids.add("unassigned")

        account_ids = sorted({
            value
            for value in request.POST.getlist("account_ids")
            if value in valid_account_ids
        })

        types = [
            value
            for value in ("P", "T")
            if value in request.POST.getlist("types")
        ]

        phantoms = request.POST.get("phantoms", "all")
        if phantoms not in ("all", "active", "none"):
            phantoms = "all"

        settings = {
            "category_match": request.POST.get(
                "category_match", ""
            ).strip()[:200],
            "types": types,
            "account_ids": account_ids,
            "accounts_with_budgets_only": (
                "accounts_with_budgets_only" in request.POST
            ),
            "include_closed_dates": "include_closed_dates" in request.POST,
            "include_future": "include_future" in request.POST,
            "phantoms": phantoms,
            "sticky_selector": "sticky_selector" in request.POST,
            "sticky_headings": "sticky_headings" in request.POST,
        }

        instance = get_manager_instance(request)

        if not instance:
            return HttpResponse(
                "Settings could not identify this Budget Manager window. "
                "Refresh the page and try again.",
                status=400,
            )

        instances = dict(
            request.session.get("manager_settings_by_instance", {})
        )
        instances[instance] = settings
        request.session["manager_settings_by_instance"] = instances

        sorting = request.session.get("manager_sorting", {})

        query_string = urlencode({
            "scheme": request.POST.get("scheme", ""),
            "period": request.POST.get("period", ""),
            "selected_date": request.POST.get("selected_date", ""),
            "manager_view": request.session.get(
                "manager_view", "budgets"
            ),
            "manager_instance": get_manager_instance(request),
            "sort_field": sorting.get("sort_field", "due_date"),
            "sort_direction": sorting.get("sort_direction", "asc"),
        })

        response = HttpResponse(status=200)
        response["HX-Redirect"] = (
            f"{reverse('budget-manager')}?{query_string}"
        )
        return response

