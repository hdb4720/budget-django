from decimal import Decimal, DecimalException, ROUND_HALF_UP

from django.core.exceptions import ValidationError


CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _money(value, description):
    """Read a finite monetary value at currency precision."""
    try:
        amount = Decimal(
            str(value).strip().replace(",", "")
        )

        if not amount.is_finite():
            raise ValueError("Non-finite amount")

        return amount.quantize(
            CENT,
            rounding=ROUND_HALF_UP,
        )
    except (DecimalException, ValueError, TypeError):
        raise ValidationError(
            f"Missing or invalid monetary value: {description}."
        ) from None


def _read_value(raw, row_index, columns, description):
    """
    Read a value from each configured column and require agreement.

    row_index uses Python indexing.
    columns use spreadsheet numbering, starting at 1.
    """
    values = []

    for column in columns:
        try:
            value = raw.iloc[row_index, column - 1]
        except IndexError:
            raise ValidationError(
                f"The report is missing the cell for {description}."
            ) from None

        values.append(
            _money(
                value,
                f"{description}, column {column}",
            )
        )

    if not values or any(
        value != values[0] for value in values[1:]
    ):
        raise ValidationError(
            f"The report's repeated values disagree for "
            f"{description}."
        )

    return values[0]


def validate_report_totals(raw, layout, rows):
    """
    Check exported balances and totals against parsed transactions.

    Raises ValidationError before posting if anything disagrees.
    """
    footer = layout["footer"]
    columns = footer["value_columns"]

    detail_start = layout["detail_row"] - 1
    footer_start = len(raw) - layout["total_lines"]

    if footer_start < detail_start:
        raise ValidationError(
            "The report is too short for its configured layout."
        )

    opening = _read_value(
        raw,
        footer["opening_balance_row"] - 1,
        columns,
        "opening balance",
    )

    totals = {
        name: _read_value(
            raw,
            offset,
            columns,
            name.replace("_", " "),
        )
        for name, offset in footer["rows"].items()
    }

    errors = []

    if totals["inflows"] < ZERO:
        errors.append("Reported inflows must not be negative.")

    if totals["outflows"] > ZERO:
        errors.append("Reported outflows must not be positive.")

    if totals["inflows"] + totals["outflows"] != totals["net"]:
        errors.append(
            "Reported inflows plus outflows do not equal net total."
        )

    if totals["period_net"] != totals["net"]:
        errors.append(
            "Reported period activity does not equal net total."
        )

    if opening + totals["net"] != totals["closing_balance"]:
        errors.append(
            "Opening balance plus net total does not equal "
            "closing balance."
        )

    amounts = [
        _money(row["amount"], f"transaction {position}")
        for position, row in enumerate(rows, start=1)
    ]

    calculated = {
        "inflows": sum(
            (amount for amount in amounts if amount > ZERO),
            ZERO,
        ),
        "outflows": sum(
            (amount for amount in amounts if amount < ZERO),
            ZERO,
        ),
        "net": sum(amounts, ZERO),
    }

    for name, actual in calculated.items():
        expected = totals[name]

        if actual != expected:
            errors.append(
                f"{name.title()} mismatch: "
                f"Quicken reports {expected:,.2f}; "
                f"parsed transactions total {actual:,.2f}."
            )

    if errors:
        raise ValidationError(errors)

    return {
        **totals,
        "opening_balance": opening,
        "parsed_count": len(amounts),
    }
