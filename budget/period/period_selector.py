# budget/services/period_selector.py

from datetime import datetime
from django.utils import timezone
from budget.models import PeriodScheme, Period

def get_period_selector(selected):
    selected_scheme = selected["selected_scheme"]
    selected_period = selected["selected_period"]
    selected_date = selected["selected_date"]

    schemes = PeriodScheme.objects.all()

    if selected_scheme:
        scheme = schemes.get(id=selected_scheme)
    elif selected_period:
        scheme_id = Period.objects.values_list(
            "scheme_id",
            flat=True,
        ).get(id=selected_period)
        scheme = schemes.get(id=scheme_id)
    else:
        scheme = schemes.first()

    periods = Period.objects.filter(
        scheme_id=scheme.id
        ).order_by("start_date")
    
    if not selected_period:
        if not selected_date:
            selected_date = timezone.localdate()
    else:
        period = periods.get(id=selected_period)
        selected_date = period.end_date
        
    period = periods.get(
        start_date__lte=selected_date,
        end_date__gte=selected_date
    )
    
    period_list = list(periods)
    try:
        index = period_list.index(period)
    except ValueError:
        index = -1

    prev_period = period_list[index - 1] if index > 0 else None
    next_period = period_list[index + 1] if index < len(period_list) - 1 else None
    
    return {
        "schemes": schemes,
        "periods": periods,
        "scheme": scheme,
        "period": period,
        "prev_period": prev_period,
        "next_period": next_period,
        "selected_date": selected_date,
    }
