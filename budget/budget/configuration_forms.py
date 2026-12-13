from django import forms

from budget.models import Account, PeriodScheme


DISPLAY_FLAGS = (
    "accounts_with_budgets_only",
    "include_closed_dates",
    "include_future",
    "sticky_selector",
    "sticky_headings",
)


class ManagerConfigurationForm(forms.Form):
    default_scheme = forms.ModelChoiceField(
        queryset=PeriodScheme.objects.all(),
        required=False,
        empty_label="Use the first available scheme",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    category_match = forms.CharField(
        required=False,
        max_length=200,
    )

    types = forms.MultipleChoiceField(
        choices=(("P", "Planned"), ("T", "Transient")),
        required=False,
    )

    account_ids = forms.MultipleChoiceField(
        required=False,
    )

    phantoms = forms.ChoiceField(
        choices=(
            ("all", "Show all"),
            ("active", "Activity this period"),
            ("none", "Hide all"),
        ),
    )

    accounts_with_budgets_only = forms.BooleanField(required=False)
    include_closed_dates = forms.BooleanField(required=False)
    include_future = forms.BooleanField(required=False)
    sticky_selector = forms.BooleanField(required=False)
    sticky_headings = forms.BooleanField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        choices = [
            (str(account.id), str(account))
            for account in Account.objects.order_by("short_name")
        ]
        choices.append(("unassigned", "Unassigned"))

        self.fields["account_ids"].choices = choices

        # None means all accounts, including future additions.
        # Expand it into checked boxes for editing.
        if not self.is_bound:
            selected = self.initial.get("account_ids")

            if selected is None:
                selected = [value for value, label in choices]
            else:
                valid = {value for value, label in choices}
                selected = [
                    str(value)
                    for value in selected
                    if str(value) in valid
                ]

            self.initial["account_ids"] = selected

    def get_settings(self):
        selected = set(self.cleaned_data["account_ids"])
        all_accounts = {
            value
            for value, label in self.fields["account_ids"].choices
        }

        result = {
            "category_match": self.cleaned_data["category_match"],
            "types": self.cleaned_data["types"],
            "account_ids": (
                None
                if selected == all_accounts
                else sorted(selected)
            ),
            "phantoms": self.cleaned_data["phantoms"],
        }

        for name in DISPLAY_FLAGS:
            result[name] = self.cleaned_data[name]

        return result