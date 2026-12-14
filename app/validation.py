"""Validate the supported sales CSV without calculating business metrics."""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date

REQUIRED_HEADERS = ("date", "product", "region", "revenue", "units_sold")
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
MAX_PRODUCTS = 50
MAX_REGIONS = 20
MAX_MONTHS = 120
MAX_REVENUE_CENTS = 100_000_000_000_000  # 1 trillion monetary units per row.
MAX_UNITS = 9_223_372_036_854_775_807

# The file-size bound is also the largest possible field. Avoid csv's smaller
# default field limit rejecting an otherwise supported upload.
csv.field_size_limit(MAX_FILE_BYTES)


class SalesValidationError(ValueError):
    """A user-facing dataset problem, optionally tied to a CSV row and field."""

    def __init__(
        self,
        message: str,
        *,
        row: int | None = None,
        field: str | None = None,
        status_code: int = 422,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.row = row
        self.field = field
        self.status_code = status_code


@dataclass(frozen=True)
class SalesRow:
    date: date
    product: str
    region: str
    revenue_cents: int
    units_sold: int


def _validate_quote_syntax(text: str) -> None:
    # csv.reader(strict=True) still permits bare quotes inside unquoted fields.
    # Check that quotes open at a field boundary and are escaped when internal.
    state = "start"
    line = 1
    for index, character in enumerate(text):
        if state == "quoted":
            if character == '"':
                state = "after_quote"
        elif state == "after_quote" and character == '"':
            state = "quoted"  # A doubled quote is an escaped literal quote.
        elif character in ",\r\n":
            state = "start"
        elif state == "start":
            state = "quoted" if character == '"' else "unquoted"
        elif character == '"' or state == "after_quote":
            raise SalesValidationError("Malformed CSV quoting.", row=line)
        if character == "\n" or (
            character == "\r" and (index + 1 == len(text) or text[index + 1] != "\n")
        ):
            line += 1
    if state == "quoted":
        raise SalesValidationError("Unclosed quoted CSV field.", row=line)


def _parse_revenue(value: str, row: int) -> int:
    if re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value) is None:
        raise SalesValidationError(
            "Use a nonnegative plain decimal with at most two decimal places.",
            row=row,
            field="revenue",
        )
    whole, _, fraction = value.partition(".")
    whole = whole.lstrip("0") or "0"
    # Check length before int conversion, including adversarially long numbers.
    if len(whole) > 13:
        raise SalesValidationError(
            "Revenue must not exceed 1000000000000.00 per row.",
            row=row,
            field="revenue",
        )
    cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
    if cents > MAX_REVENUE_CENTS:
        raise SalesValidationError(
            "Revenue must not exceed 1000000000000.00 per row.",
            row=row,
            field="revenue",
        )
    return cents


def _parse_units(value: str, row: int) -> int:
    if re.fullmatch(r"[0-9]+", value) is None:
        raise SalesValidationError(
            "Use a nonnegative integer for units_sold.", row=row, field="units_sold"
        )
    digits = value.lstrip("0") or "0"
    if len(digits) > 19 or (len(digits) == 19 and digits > str(MAX_UNITS)):
        raise SalesValidationError(
            f"units_sold must not exceed {MAX_UNITS}.", row=row, field="units_sold"
        )
    return int(digits)


def validate_sales_csv(content: bytes) -> list[SalesRow]:
    """Return validated rows, preserving duplicates; never persist the upload."""
    if len(content) > MAX_FILE_BYTES:
        raise SalesValidationError("CSV exceeds the 5 MiB file limit.", status_code=413)
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SalesValidationError("CSV must be UTF-8 encoded.") from error
    if "\x00" in text:
        raise SalesValidationError("CSV must not contain NUL characters.")
    _validate_quote_syntax(text)

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    rows: list[SalesRow] = []
    products: set[str] = set()
    regions: set[str] = set()
    months: set[tuple[int, int]] = set()
    try:
        headers = next(reader, None)
        if headers is None or len(headers) != len(REQUIRED_HEADERS) or set(headers) != set(REQUIRED_HEADERS):
            raise SalesValidationError(
                "Headers must contain exactly date, product, region, revenue, units_sold, each once.",
                row=1,
            )
        for record in reader:
            row_number = reader.line_num
            if len(rows) >= MAX_ROWS:
                raise SalesValidationError("CSV exceeds 10000 data rows.", row=row_number)
            if len(record) != len(headers):
                raise SalesValidationError(
                    "Each data row must contain exactly five values; blank rows are invalid.",
                    row=row_number,
                )
            values = dict(zip(headers, record))
            for field, value in values.items():
                if not value.strip():
                    raise SalesValidationError("A required value is blank.", row=row_number, field=field)

            raw_date = values["date"]
            try:
                if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw_date) is None:
                    raise ValueError
                parsed_date = date.fromisoformat(raw_date)
            except ValueError as error:
                raise SalesValidationError(
                    "Use a valid calendar date in YYYY-MM-DD format.", row=row_number, field="date"
                ) from error

            parsed = SalesRow(
                date=parsed_date,
                product=values["product"],
                region=values["region"],
                revenue_cents=_parse_revenue(values["revenue"], row_number),
                units_sold=_parse_units(values["units_sold"], row_number),
            )
            products.add(parsed.product)
            regions.add(parsed.region)
            months.add((parsed.date.year, parsed.date.month))
            for observed, limit, field in (
                (products, MAX_PRODUCTS, "product"),
                (regions, MAX_REGIONS, "region"),
                (months, MAX_MONTHS, "date"),
            ):
                if len(observed) > limit:
                    raise SalesValidationError(
                        f"CSV exceeds the {limit} distinct {field} values limit"
                        + (" (observed calendar months)." if field == "date" else "."),
                        row=row_number,
                        field=field,
                    )
            rows.append(parsed)
    except csv.Error as error:
        raise SalesValidationError("Malformed CSV record or quoting.", row=reader.line_num or 1) from error

    if not rows:
        raise SalesValidationError("CSV must contain at least one data row.")
    return rows
