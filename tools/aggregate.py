"""Shared deterministic calculations for both Docker tools."""

from pathlib import Path

import pandas as pd


def calculate_metrics(csv_path: Path) -> dict:
    frame = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    # Object columns retain Python integers, including units beyond int64 totals.
    def cents(value: str) -> int:
        whole, _, fraction = value.partition(".")
        return int(whole) * 100 + int(fraction.ljust(2, "0"))

    frame["revenue_cents"] = pd.Series([cents(value) for value in frame["revenue"]], dtype=object)
    frame["units"] = pd.Series([int(value) for value in frame["units_sold"]], dtype=object)
    frame["month"] = frame["date"].str.slice(0, 7)

    def grouped(column: str) -> dict[str, int]:
        groups = frame.groupby(column, sort=True)["revenue_cents"]
        return {label: sum((int(value) for value in values), 0) for label, values in groups}

    monthly, products, regions = grouped("month"), grouped("product"), grouped("region")

    def tied(values: dict[str, int], best: bool) -> list[str]:
        target = (max if best else min)(values.values())
        return [label for label, value in values.items() if value == target]

    return {
        "schema_version": 1,
        "row_count": len(frame),
        "total_revenue_cents": sum((int(value) for value in frame["revenue_cents"]), 0),
        "total_units_sold": sum((int(value) for value in frame["units"]), 0),
        "monthly_revenue_cents": monthly,
        "revenue_by_product_cents": products,
        "revenue_by_region_cents": regions,
        "best_products": tied(products, True),
        "worst_products": tied(products, False),
        "best_regions": tied(regions, True),
        "worst_regions": tied(regions, False),
        "currency": "unspecified",
        "limitations": [
            "Each row's revenue is already its total; identical rows are retained.",
            "Only observed months are included; missing months are not zero sales.",
            "One currency is assumed; no currency conversion or causal inference is performed.",
        ],
    }
