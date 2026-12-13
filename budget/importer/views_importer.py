import logging
from urllib.parse import urlsplit
from uuid import uuid4

from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import ValidationError
from django.shortcuts import render

from django.urls import reverse

from budget.importer.forms import TransactionImportForm
from budget.importer.layouts import LAYOUTS
from budget.importer.parser.transaction_parser import parse_excel
from budget.importer.transform.import_engine import run_import

logger = logging.getLogger(__name__)

def get_manager_return_url(request):
    manager_path = reverse("budget-manager")

    if request.method == "POST":
        candidate = request.POST.get("next", "")
    else:
        candidate = request.GET.get("next", "")

    try:
        parts = urlsplit(candidate)
    except ValueError:
        return manager_path

    # Accept only a local return to Budget Manager.
    if (
        parts.scheme
        or parts.netloc
        or parts.path != manager_path
        or parts.fragment
        or "\\" in candidate
        or any(ord(character) < 32 for character in candidate)
    ):
        return manager_path

    return candidate


@staff_member_required(login_url="admin:login")
def transaction_import_view(request):
    manager_return_url = get_manager_return_url(request)

    if request.method == "POST":

        import_trace = uuid4().hex[:12]

        logger.info(
            "Import started trace=%s user_id=%s htmx=%s",
            import_trace,
            request.user.pk,
            request.headers.get("HX-Request", ""),
        )

        form = TransactionImportForm(request.POST, request.FILES)

        if form.is_valid():
            file = form.cleaned_data["file"]
            layout_key = form.cleaned_data["layout"]
            dry_run = form.cleaned_data.get("dry_run", False)
            display_results = form.cleaned_data.get("display_results", False)
            # 1. Select layout
            layout = LAYOUTS[layout_key]["layout"]
            try:
                # 2. Parse Excel using the shared parser
                (
                    df_rows,
                    df_start,
                    df_end,
                    report_totals,
                ) = parse_excel(
                    file,
                    layout,
                    include_totals=True,
                )
                # 3. Run reconciliation using the shared import engine
                result = run_import(
                    df_rows=df_rows,
                    df_start=df_start,
                    df_end=df_end,
                    dry_run=dry_run,
                    display_results=display_results,
                    report_totals=report_totals,
                )
            except ValidationError as error:
                logger.warning(
                    "Import rejected trace=%s errors=%s",
                    import_trace,
                    "; ".join(error.messages),
                )
                form.add_error(None, error)
                return render(
                    request,
                    "importer/import_form.html",
                    {
                        "form": form,
                        "title": "Import Transactions",
                        "manager_return_url": manager_return_url,
                    },
                )
            except Exception:
                logger.exception(
                    "Import failed unexpectedly trace=%s",
                    import_trace,
                )
                raise

            logger.info(
                "Import completed trace=%s dry_run=%s "
                "start=%s end=%s summary=%s balances_validated=%s",
                import_trace,
                dry_run,
                df_start,
                df_end,
                result["summary"],
                result["balance_validation"] is not None,
            )

            # 4. Define headers and fields
            insert_headers = [
                "Account", 
                "Category", 
                "Date", 
                "Description", 
                "Memo", 
                "Amount", 
                "Seq"
            ]
            insert_fields  = [
                ("account_name", "text"),
                ("category_path", "text"),
                ("trn_date", "date"),
                ("description", "text"),
                ("memo", "text"),
                ("amount", "dec2"),
                ("seq", "int"),
            ]

            delete_headers = [
                "ID", 
                "Account", 
                "Category", 
                "Date", 
                "Description", 
                "Memo", 
                "Amount", 
                "Seq"
            ]
            delete_fields  = [
                ("id", "rawint"),
                ("account_name", "text"),
                ("category_path", "text"),
                ("trn_date", "date"),
                ("description", "text"),
                ("memo", "text"),
                ("amount", "dec2"),
                ("seq", "rawint"),
            ]

            # 5. Render results
            return render(
                request,
                "importer/import_results.html",
                {
                    "result": result, 
                    "title": "Import Results",
                    "insert_headers": insert_headers,
                    "insert_fields": insert_fields,
                    "delete_headers": delete_headers,
                    "delete_fields": delete_fields,
                    "manager_return_url": manager_return_url,
                },
            )

    else:
        form = TransactionImportForm()

    return render(
        request,
        "importer/import_form.html",
        {
            "form": form,
            "title": "Import Transactions",
            "manager_return_url": manager_return_url,
        },
    )
