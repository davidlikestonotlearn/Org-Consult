import csv
import io
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import pytest

from app.validation import (
    MAX_FILE_BYTES,
    MAX_UNITS,
    SalesValidationError,
    validate_sales_csv,
)

HEADER = ["date", "product", "region", "revenue", "units_sold"]
DEFAULT_ROW = ["2026-01-15", "Laptop", "West", "1200", "2"]
SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "sales.csv"


def sales_csv(rows=None, headers=None):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(HEADER if headers is None else headers)
    writer.writerows([DEFAULT_ROW] if rows is None else rows)
    return buffer.getvalue().encode("utf-8")


def changed(field, value):
    record = DEFAULT_ROW.copy()
    record[HEADER.index(field)] = value
    return record


def test_valid_rows_preserve_exact_cents_and_duplicates():
    row = changed("revenue", "0.29")
    rows = validate_sales_csv(sales_csv([row, row]))
    assert len(rows) == 2
    assert rows[0] == rows[1]
    assert rows[0].revenue_cents == 29
    assert rows[0].units_sold == 2
    assert rows[0].date.isoformat() == "2026-01-15"


def test_reordered_headers_and_quoted_labels():
    rows = validate_sales_csv(
        sales_csv(
            [["West", "0", "2024-02-29", "0.0", 'Laptop, 15" model']],
            ["region", "units_sold", "date", "revenue", "product"],
        )
    )
    assert rows[0].product == 'Laptop, 15" model'
    assert rows[0].revenue_cents == 0
    assert rows[0].units_sold == 0


def test_quoted_multiline_field_and_crlf_records():
    record = changed("product", 'Laptop,\n15" model')
    row = validate_sales_csv(sales_csv([record]))[0]
    assert row.product == 'Laptop,\n15" model'


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"\n",
        sales_csv([]),
        sales_csv(headers=HEADER[:-1]),
        sales_csv(headers=HEADER + ["extra"]),
        sales_csv(headers=["date", "product", "region", "revenue", "revenue"]),
        sales_csv(headers=["Date", *HEADER[1:]]),
        sales_csv(headers=[" date", *HEADER[1:]]),
        sales_csv().replace(b",", b";"),
        b"\xef\xbb\xbf" + sales_csv(),
    ],
)
def test_invalid_or_empty_headers_and_datasets(content):
    with pytest.raises(SalesValidationError):
        validate_sales_csv(content)


@pytest.mark.parametrize(
    "record",
    [DEFAULT_ROW[:-1], DEFAULT_ROW + ["extra"], []],
)
def test_wrong_record_width_and_blank_records(record):
    with pytest.raises(SalesValidationError) as raised:
        validate_sales_csv(sales_csv([record]))
    assert raised.value.row == 2


@pytest.mark.parametrize("field", HEADER)
@pytest.mark.parametrize("value", ["", " \t"])
def test_required_values_identify_row_and_field(field, value):
    with pytest.raises(SalesValidationError) as raised:
        validate_sales_csv(sales_csv([changed(field, value)]))
    assert raised.value.row == 2
    assert raised.value.field == field


@pytest.mark.parametrize("value", ["2026-02-29", "2026-13-01", "2026-1-15", "20260115", "01/15/2026", "0000-01-01", "2026-01-15T00:00:00", " 2026-01-15"])
def test_invalid_dates(value):
    with pytest.raises(SalesValidationError) as raised:
        validate_sales_csv(sales_csv([changed("date", value)]))
    assert raised.value.field == "date"


@pytest.mark.parametrize("value", ["NaN", "nan", "inf", "Infinity", "-1", "+1", "1e2", "1,000", "$1", "1.001", ".5", "1.", " 1", "1 ", "١٢", "1000000000000.01", "9" * 5000])
def test_invalid_revenue(value):
    with pytest.raises(SalesValidationError) as raised:
        validate_sales_csv(sales_csv([changed("revenue", value)]))
    assert raised.value.field == "revenue"


@pytest.mark.parametrize("value", ["-1", "+1", "1.0", "1e2", "NaN", "inf", "1,000", " 1", "١٢", str(MAX_UNITS + 1), "9" * 5000])
def test_invalid_units(value):
    with pytest.raises(SalesValidationError) as raised:
        validate_sales_csv(sales_csv([changed("units_sold", value)]))
    assert raised.value.field == "units_sold"


def test_numeric_maxima_and_many_leading_zeros_are_safe():
    record = changed("revenue", "1000000000000.00")
    record[-1] = str(MAX_UNITS)
    rows = validate_sales_csv(sales_csv([record]))
    assert rows[0].revenue_cents == 100_000_000_000_000
    assert rows[0].units_sold == MAX_UNITS
    zeros = "0" * 5000
    row = changed("revenue", zeros + "1.01")
    row[-1] = zeros + "1"
    parsed = validate_sales_csv(sales_csv([row]))[0]
    assert (parsed.revenue_cents, parsed.units_sold) == (101, 1)


@pytest.mark.parametrize(
    "content",
    [
        sales_csv().replace(b"Laptop", b"\xff"),
        sales_csv().replace(b"Laptop", b"Lap\x00top"),
        b"date,product,region,revenue,units_sold\n2026-01-15,\"unclosed,West,1,1\n",
        b'date,product,region,revenue,units_sold\n2026-01-15,"Laptop"oops,West,1,1\n',
        b'date,product,region,revenue,units_sold\n2026-01-15,Lap"top,West,1,1\n',
    ],
)
def test_bad_encoding_or_malformed_csv(content):
    with pytest.raises(SalesValidationError):
        validate_sales_csv(content)


def test_byte_limit_accepts_exact_boundary_and_rejects_one_more():
    prefix = b"date,product,region,revenue,units_sold\n2026-01-15,"
    suffix = b",West,0,0\n"
    content = prefix + b"a" * (MAX_FILE_BYTES - len(prefix) - len(suffix)) + suffix
    assert len(content) == MAX_FILE_BYTES
    assert len(validate_sales_csv(content)) == 1
    with pytest.raises(SalesValidationError) as raised:
        validate_sales_csv(content + b"x")
    assert raised.value.status_code == 413


def test_row_limit_retains_duplicates_at_boundary():
    assert len(validate_sales_csv(sales_csv([DEFAULT_ROW] * 10_000))) == 10_000
    with pytest.raises(SalesValidationError) as raised:
        validate_sales_csv(sales_csv([DEFAULT_ROW] * 10_001))
    assert raised.value.row == 10_002


@pytest.mark.parametrize("field,limit", [("product", 50), ("region", 20)])
def test_category_limit_boundaries(field, limit):
    records = [changed(field, f"Category {index}") for index in range(limit + 1)]
    assert len(validate_sales_csv(sales_csv(records[:-1]))) == limit
    with pytest.raises(SalesValidationError) as raised:
        validate_sales_csv(sales_csv(records))
    assert raised.value.field == field


def test_observed_month_limit_boundaries():
    records = [
        changed("date", f"{2020 + index // 12:04d}-{index % 12 + 1:02d}-01")
        for index in range(121)
    ]
    assert len(validate_sales_csv(sales_csv(records[:-1]))) == 120
    with pytest.raises(SalesValidationError) as raised:
        validate_sales_csv(sales_csv(records))
    assert raised.value.field == "date"


def test_observed_months_are_not_elapsed_months():
    records = [changed("date", "2000-01-01"), changed("date", "2026-01-01")]
    assert len(validate_sales_csv(sales_csv(records))) == 2


def test_synthetic_fixture_and_independent_expected_totals():
    validated = validate_sales_csv(SAMPLE.read_bytes())
    assert len(validated) == 10
    assert validated[-1] == validated[-2]
    # Fixture verification only: the application has no aggregation tool in Phase 1.
    total = Decimal("0")
    by_month = defaultdict(Decimal)
    by_product = defaultdict(Decimal)
    by_region = defaultdict(Decimal)
    units = 0
    with SAMPLE.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            revenue = Decimal(row["revenue"])
            total += revenue
            by_month[row["date"][:7]] += revenue
            by_product[row["product"]] += revenue
            by_region[row["region"]] += revenue
            units += int(row["units_sold"])
    assert total == Decimal("6851.50")
    assert units == 28
    assert by_month == {"2026-01": Decimal("2100.50"), "2026-02": Decimal("2050.75"), "2026-03": Decimal("2700.25")}
    assert by_product == {"Laptop": Decimal("5100.00"), "Monitor": Decimal("1351.50"), "Keyboard": Decimal("400.00")}
    assert by_region == {"West": Decimal("3450.75"), "East": Decimal("3400.75")}
