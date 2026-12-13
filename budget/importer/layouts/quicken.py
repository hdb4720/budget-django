QUICKEN_LAYOUT = {
    "title_row": 1,
    "date_range_row": 3,
    "date_range_pattern": "through",
    "header_row": 5,
    "detail_row": 9,
    "total_lines": 9,
    "footer": {
        # Spreadsheet column numbers, starting at 1.
        "value_columns": [2, 8],  # B and H
        "opening_balance_row": 8,

        # Negative positions count backward from the final row.
        "rows": {
            "period_net": -9,
            "closing_balance": -7,
            "inflows": -5,
            "outflows": -3,
            "net": -1,
        },
    },
    "required_columns": ["account", "trn_date", "category", "description", "amount"],
    "optional_columns": ["memo"],
    "column_defaults": {
        "category": "Uncategorized",
        "description": "",
        "memo": "",
    },
"report_map": {
    "account": "account",
    "category": "category",
    "date": "trn_date",
    "amount": "amount",
    "description": "description",
    "memo": "memo",
},
"column_map": {
    "account": "account_name",
    "category": "category_path",
    "trn_date": "trn_date",
    "amount": "amount",
    "description": "description",
    "memo": "memo",
},
    "column_normalization": {
        "strip": True,
        "lower": True,
        "spaces_to_underscores": True,
    },
    "data_starts_after_header": True,
    "max_rows": None,
    "date_format": None,
}
