# AI Agent Orchestration Engine

Phase 1 provides a FastAPI backend that validates a supported sales CSV. It does not start a workflow or call AI. The project architecture is in [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md); phase boundaries and acceptance criteria are in [DEVELOPMENT_PHASES.md](DEVELOPMENT_PHASES.md).

## Setup and run

Use Python 3.11 or newer. The planned development environment is Ubuntu in WSL2. Open a WSL terminal in this project directory, then run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

The Python installation must include pip and venv support. If Ubuntu reports that ensurepip is unavailable, install the venv package and repeat the setup commands:

```bash
sudo apt update
sudo apt install python3-venv
```

For a separately installed Python version, use its matching venv package instead. No Docker image or AI credentials are needed for Phase 1. Docker becomes required in Phase 3.

Open [the API documentation](http://localhost:8000/docs), expand `POST /runs`, select **Try it out**, choose `sample_data/sales.csv`, and execute. A successful upload returns:

```json
{"valid": true, "execution_started": false, "row_count": 10}
```

The response means the data passed validation. Phase 1 creates no run ID, stores no uploaded dataset in the project, and performs no sales aggregation. Scheduling, Docker processing, and AI calls belong to later phases. Uploaded names and content types do not control file paths or determine whether the CSV is valid.

You can also upload from a terminal:

```bash
curl -F 'file=@sample_data/sales.csv' http://localhost:8000/runs
```

## CSV contract

Use UTF-8, comma-separated CSV with exactly these five headers, each present once, in any order:

```csv
date,product,region,revenue,units_sold
2026-01-15,Laptop,West,1200.00,2
```

- Dates are valid calendar dates in exactly `YYYY-MM-DD` form.
- Product and region labels must not be blank. Quoted commas and escaped quotes are supported. Labels are preserved as supplied; no category cleanup is performed.
- Revenue is a nonnegative plain decimal with zero, one, or two decimal places, up to **1,000,000,000,000.00 per row**. It is parsed into integer cents, never binary floating point. No signs, currency symbols, thousands separators, or exponent notation are accepted.
- Units are ASCII nonnegative integers, up to **9,223,372,036,854,775,807 per row**. Zero units and zero revenue are valid. Bounds are checked before converting long input strings to integers.
- A row's revenue is its total: revenue `1200` with units `2` means `1200` total. Identical rows are retained, so duplicates count toward limits and later analysis.
- Assume one currency throughout the dataset. This is the user's responsibility because the format has no currency column. There is no conversion or refund support.
- Limits: **5 MiB**, **10,000 data rows**, **50 distinct products**, **20 distinct regions**, and **120 distinct observed calendar months**. Missing months are not counted as observations.
- Empty datasets, blank records, missing values, extra columns, malformed quoting, invalid UTF-8, UTF-8 byte-order marks in the header, and NUL characters are rejected. Unsupported values are not guessed or repaired.

Oversized files return HTTP **413**. Other dataset errors return **422**, with an understandable message and row/field where available. Row numbers refer to physical CSV lines; for a multiline quoted record, the row is its ending line. Validation reports the first problem found.

The 5 MiB rule limits accepted CSV contents. FastAPI parses multipart uploads before this endpoint runs and may spool them to a temporary file, so it is not a limit on total HTTP ingestion or temporary disk use. This Phase 1 service is intended for local use.

## Tests

With the virtual environment active:

```bash
python -m pytest
```

The suite checks API behavior, valid and invalid CSVs, exact cents, duplicate retention, both sides of every capacity boundary, and the sample fixture. It makes no external API calls and requires no Docker.

## Synthetic sample reference

`sample_data/sales.csv` is invented public demonstration data: 10 rows, 28 units, three products, two regions, and three observed months. The final two rows are intentionally identical. These expected figures document and test the fixture; the Phase 1 application does not calculate them.

| Measure | Expected revenue |
|---|---:|
| Total | 6851.50 |
| January 2026 | 2100.50 |
| February 2026 | 2050.75 |
| March 2026 | 2700.25 |
| Laptop | 5100.00 |
| Monitor | 1351.50 |
| Keyboard | 400.00 |
| West | 3450.75 |
| East | 3400.75 |

No currency symbol is inferred. Future Docker tool tests can use these reference figures.

## How the foundation works

`app/main.py` exposes the single upload endpoint and translates validation errors into HTTP responses. `app/validation.py` checks the file and returns typed rows, storing each revenue amount as integer cents. The API returns only the number of accepted rows and releases the upload afterward. This keeps CSV rules separate from HTTP handling and gives later phases a validated input format without building their scheduler yet.

Phase 2 has not been implemented. It requires explicit approval before work begins.
