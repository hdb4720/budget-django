# budget/budget/views_manager.py

from urllib.parse import urlencode

from django.contrib import admin, messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import ValidationError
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
from budget.budget.configuration_forms import ManagerConfigurationForm
from budget.models import BudgetManagerConfiguration

from budget.period.period_selector import get_period_selector
from budget.budget.services.manager_context import get_manager_context
from budget.budget.services.manager_detail_row import get_detail_row
from budget.budget.services.manager_requests import (
    get_manager_requests,
    get_manager_instance,
    get_transaction_filters,
    get_filtering,
    get_manager_configuration,
    get_saved_manager_defaults,
)
from budget.budget.services.budget_transfer import (
    delete_budget_with_transfer,
    get_budget_transfer,
    save_budget_with_transfer,
)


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

    def _transfer_context(self, budget_id):
        try:
            budget_id = int(budget_id)
        except (TypeError, ValueError):
            budget_id = 0

        return {
            "budget_transfer": (
                get_budget_transfer(budget_id)
                if budget_id > 0
                else None
            ),
        }

    def get(self, request):
        manager_requests = get_manager_requests(request)
        respond_to = manager_requests["respond_to"]
        selector = get_period_selector(manager_requests["selected"])

        self._sync_backdate_selection(
            request,
            selector["scheme"].id,
            selector["period"].id,
        )

        if respond_to == "new_budget":
            return render(
                request,
                "budget/manager/_selection_modal.html",
                self._new_budget_context(selector),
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

        if respond_to == "selection":
            context.update(
                self._transfer_context(
                    context["budget_form"].instance.pk
                )
            )

        if respond_to == "settings":
            configuration = get_manager_configuration(request)

            form = ManagerConfigurationForm(initial={
                **get_saved_manager_defaults(request),
                "default_scheme": (
                    configuration.default_scheme_id
                    if configuration is not None
                    else None
                ),
            })

            return render(
                request,
                "budget/manager/_settings_modal.html",
                {
                    **context,
                    "configuration_form": form,
                    "filtering": self._configuration_filtering(form),
                },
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
        if request.POST.get("action") == "configuration":
            return self._save_configuration(request)

        if request.POST.get("action") == "controls":
            return self._save_controls(request)

        try:
            manager_budget_id = int(
                request.POST.get("manager_budget_id")
            )
        except (TypeError, ValueError):
            raise Http404("Invalid budget identifier.")

        action = request.POST.get("action")

        if (
            request.POST.get("budget_entry") == "new"
            and (
                action != "create"
                or manager_budget_id != 0
            )
        ):
            return HttpResponse(
                "The Add Budget form only supports creating a new budget.",
                status=400,
            )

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

            try:
                deleted_ids = delete_budget_with_transfer(budget.pk)
            except ValidationError as error:
                messages.error(
                    request,
                    " ".join(error.messages),
                )
                return self._redirect_to_manager(request)

            if len(deleted_ids) == 2:
                message = (
                    f"Transfer deleted successfully. "
                    f"Budgets {deleted_ids[0]} and {deleted_ids[1]} "
                    f"were deleted together."
                )
            else:
                message = (
                    f"Budget {deleted_ids[0]} deleted successfully."
                )

            messages.success(request, message)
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

        try:
            saved_budget, saved_transfer = save_budget_with_transfer(
                budget_form.save(commit=False)
            )
        except ValidationError as error:
            budget_form.add_error(
                None,
                " ".join(error.messages),
            )

            return render(
                request,
                "budget/manager/_selection_modal.html",
                self._selection_context(request, budget_form),
            )

        if (
            is_backdated
            and date_needs_warning
            and backdate_confirmed
            and request.POST.get("suppress_backdate_warning") == "yes"
        ):
            request.session["backdate_warning_exemption"] = selection

        operation = "created" if action == "create" else "updated"

        if saved_transfer is not None:
            message = (
                f"Transfer {saved_transfer.pk} {operation} successfully. "
                f"Budgets {saved_transfer.withdrawal_id} and "
                f"{saved_transfer.deposit_id}. "
                f"Due date: {saved_budget.due_date:%m/%d/%Y}."
            )
        else:
            message = (
                f"Budget {saved_budget.pk} {operation} successfully. "
                f"Due date: {saved_budget.due_date:%m/%d/%Y}."
            )

        messages.success(request, message)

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

    def _new_budget_context(self, selector, budget_form=None):
        period = selector["period"]
        today = timezone.localdate()

        default_date = (
            today
            if period.start_date <= today <= period.end_date
            else period.start_date
        )

        if budget_form is None:
            budget_form = BudgetForm(initial={
                "type": Budget.BudgetType.PLANNED,
                "due_date": default_date,
            })

        return {
            **selector,
            "is_new_budget": True,
            "budget_form": budget_form,
            "budget_transfer": None,
            "manager_selection": {
                "budget_id": 0,
                "category": "",
                "actual": 0,
                "difference": 0,
            },
            "manager_row": {
                "period_id": period.pk,
                "category_id": "",
            },
        }

    def _selection_context(self, request, budget_form):
        selector = get_period_selector({
            "selected_scheme": request.POST.get("scheme"),
            "selected_period": request.POST.get("period"),
            "selected_date": parse_date(request.POST.get("selected_date", "")),
        })

        if request.POST.get("budget_entry") == "new":
            return self._new_budget_context(
                selector,
                budget_form,
            )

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
            **self._transfer_context(
                request.POST.get("manager_budget_id")
            ),
        }

    def _configuration_filtering(self, form):
        names = (
            "category_match",
            "types",
            "account_ids",
            "phantoms",
            "accounts_with_budgets_only",
            "include_closed_dates",
            "include_future",
            "sticky_selector",
            "sticky_headings",
        )

        return {
            name: form[name].value()
            for name in names
        }

    def _save_configuration(self, request):
        form = ManagerConfigurationForm(request.POST)
        valid = form.is_valid()

        mode = request.POST.get("configuration_action", "save")

        if mode not in ("save", "apply"):
            form.add_error(None, "Choose a valid save action.")
            valid = False

        if not get_manager_instance(request):
            form.add_error(
                None,
                "This window could not be identified. "
                "Reload Budget Manager and try again.",
            )
            valid = False

        if not valid:
            return render(
                request,
                "budget/manager/_settings_modal.html",
                {
                    "configuration_form": form,
                    "filtering": self._configuration_filtering(form),
                    "accounts": Account.objects.order_by("short_name"),
                    "scheme": {"id": request.POST.get("scheme", "")},
                    "period": {"id": request.POST.get("period", "")},
                    "selected_date": parse_date(
                        request.POST.get("selected_date", "")
                    ),
                },
            )

        # Preserve this tab's settings before changing saved defaults.
        current_settings = get_filtering(request)
        saved_settings = form.get_settings()

        BudgetManagerConfiguration.objects.update_or_create(
            user=request.user,
            defaults={
                "default_scheme": form.cleaned_data["default_scheme"],
                "default_settings": saved_settings,
            },
        )

        if mode == "apply":
            messages.success(
                request,
                "Configuration saved and applied to this tab.",
            )
            settings_to_apply = saved_settings
        else:
            messages.success(
                request,
                "Configuration saved. This tab's settings were retained.",
            )
            settings_to_apply = current_settings

        return self._store_manager_settings(
            request,
            settings_to_apply,
        )

    def _save_controls(self, request):
        if request.POST.get("controls_action") == "reset":
            messages.success(
                request,
                "Saved defaults applied to this tab.",
            )
            return self._store_manager_settings(
                request,
                get_saved_manager_defaults(request),
            )

        settings = dict(get_filtering(request))

        type_choice = request.POST.get("control_type", "all")
        phantoms = request.POST.get("phantoms", "all")
        include_future = request.POST.get("include_future", "1")

        type_choices = {
            "all": ["P", "T"],
            "P": ["P"],
            "T": ["T"],
            "none": [],
        }

        if (
            type_choice not in type_choices
            or phantoms not in ("all", "active", "none")
            or include_future not in ("0", "1")
        ):
            return HttpResponse(
                "An invalid control option was selected.",
                status=400,
            )

        valid_account_ids = {
            str(account_id)
            for account_id in Account.objects.values_list(
                "id", flat=True
            )
        }
        valid_account_ids.add("unassigned")

        selected_account_ids = set(
            request.POST.getlist("account_ids")
        )

        if not selected_account_ids.issubset(valid_account_ids):
            return HttpResponse(
                "A selected account is not valid.",
                status=400,
            )

        settings.update({
            "account_ids": (
                None
                if selected_account_ids == valid_account_ids
                else sorted(selected_account_ids)
            ),
            "accounts_with_budgets_only": (
                "accounts_with_budgets_only" in request.POST
            ),
            "category_match": request.POST.get(
                "category_match", ""
            ).strip()[:200],
            "types": type_choices[type_choice],
            "phantoms": phantoms,
            "include_future": include_future == "1",
        })

        return self._store_manager_settings(request, settings)

    def _store_manager_settings(self, request, settings):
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
