import csv
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from django.conf import settings


def excel_value(value):
    """
    Convert Python values into values that are easy for Excel to import.
    """
    if value is None:
        return ""

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    if isinstance(value, Decimal):
        return str(value)

    return value

def write_csv(filename, fieldnames, rows):
    """
    Write a list of dictionaries to a CSV file.
    """
    export_directory = (
        Path(settings.BASE_DIR)
        / "sandbox_exports"
    )

    export_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_path = export_directory / filename

    with output_path.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as csv_file:
        writer = csv.DictWriter(
            csv_file,
            fieldnames=fieldnames,
        )

        writer.writeheader()

        for row in rows:
            writer.writerow({
                key: excel_value(row.get(key))
                for key in fieldnames
            })

    return output_path

