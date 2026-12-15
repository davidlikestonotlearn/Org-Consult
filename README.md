# AI Agent Orchestration Engine

The backend validates a supported sales CSV, starts a simulated workflow, and exposes its progress and event logs. Phase 2 demonstrates the reusable DAG scheduler and concurrent execution. The project architecture is in [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md); phase boundaries and acceptance criteria are in [DEVELOPMENT_PHASES.md](DEVELOPMENT_PHASES.md).

## Setup and run

Use Python 3.11 or newer and Ubuntu in WSL2. The project is stored on Windows; open Ubuntu and enter its mounted directory:

```bash
cd /mnt/c/Users/david/OneDrive/Documents/Project/Org-Consult
```

For a fresh checkout, create and install the project environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
```

The Python installation must include pip and venv support. If Ubuntu reports that ensurepip is unavailable, install the venv package and repeat the setup commands:

```bash
sudo apt update
sudo apt install python3-venv
```

For a separately installed Python version, use its matching venv package instead. If this project's existing environment already has pip and dependencies but lacks `activate` after an interrupted setup, restore its scripts with `python3 -m venv --without-pip .venv`. This recovery step does not install pip in a fresh environment.

For normal use, activate the existing environment and start the server:

```bash
source .venv/bin/activate
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Use one server process/worker. Restart an already-running Phase 1 server with Ctrl+C and the command above to load the updated code. No Docker image or AI credentials are needed in Phase 2. Docker tools begin in Phase 3 and real AI begins in Phase 4.

## Upload, check progress, and read logs

Open [the API documentation](http://localhost:8000/docs), expand `POST /runs`, select **Try it out**, choose `sample_data/sales.csv`, and execute. A valid upload now returns **HTTP 202 Accepted** with a generated `run_id`, status, row count, and `simulated: true`. Copy that run ID into `GET /runs/{run_id}` to see progress and `GET /runs/{run_id}/logs` to see events. Both GET endpoints have their own **Try it out** buttons.

The three tasks form this predefined workflow:

```mermaid
flowchart LR
    A[Analyst] --> W[Writer]
    V[Visualizer] --> W
```

Analyst and Visualizer are independent and start concurrently. Writer starts only after both complete successfully and receives their outputs. These are simulated async functions with short waits and explicitly labeled placeholder results; they do not produce business metrics, PNG charts, a report, or a ZIP. A `completed` status in Phase 2 means the simulated workflow completed.

From another terminal in the project directory, upload the sample:

```bash
curl -F 'file=@sample_data/sales.csv' http://localhost:8000/runs
```

Then replace `YOUR_RUN_ID` below with the returned ID:

```bash
curl http://localhost:8000/runs/YOUR_RUN_ID
curl http://localhost:8000/runs/YOUR_RUN_ID/logs
```

### Run behavior

- Run states are `pending`, `running`, `completed`, `failed`, and `timed_out`. Individual task states also include `skipped` when a prerequisite did not succeed.
- One workflow is active at a time. Additional submissions receive **409 Busy**, without entering a queue. Once the run finishes, another can start.
- Failed/timed-out tasks block their descendants while already-running independent siblings finish. Non-timeout failures take precedence over timeouts when determining the final run status. There are no automatic retries or user cancellation.
- Status polling remains available during execution. Logs record UTC timestamps, task/run IDs, state changes, and safe error codes; raw CSV rows, outputs, and exception messages are not logged.
- Events are also stored in generated `runs/<run_id>/logs.jsonl` files. These local artifacts are ignored by Git. Shutdown settles active simulated work; there are no containers to clean up yet.
- If log storage fails, the run finishes as `failed` and diagnostic events remain available in memory. An initial log failure skips execution; a later failure lets already-started work settle before releasing the busy slot.
- The run registry is held in memory. Restarting the backend loses API access to past runs; old event files remain until manually deleted and are not rediscovered. Unknown run IDs return **404**. Download delivery belongs to Phase 5.

The former Phase 1 response was validation-only:

```json
{"valid": true, "execution_started": false, "row_count": 10}
```

Phase 2 replaces that HTTP 200 contract with HTTP 202 and an actual scheduled run ID. Uploads are validated using the same strict CSV rules. Uploaded names and content types never determine storage paths or whether the CSV is valid; raw CSV uploads are not persisted during this phase.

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

The 5 MiB rule limits accepted CSV contents. FastAPI parses multipart uploads before this endpoint runs and may spool them to a temporary file, so it is not a limit on total HTTP ingestion or temporary disk use. This service is intended for local use.

## Tests

With the virtual environment active:

```bash
python -m pytest
```

The suite checks CSV validation and API behavior, graph validation and reuse, output passing, independent-task overlap, dependency waiting, failures/timeouts, single-run admission, event logs, and shutdown. Concurrency tests coordinate explicit events rather than asserting fragile timing thresholds. The suite makes no external API calls and requires no Docker.

## Synthetic sample reference

`sample_data/sales.csv` is invented public demonstration data: 10 rows, 28 units, three products, two regions, and three observed months. The final two rows are intentionally identical. These expected figures document and test the fixture; the Phase 2 simulations do not calculate them.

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

`app/main.py` exposes upload, status, and logs endpoints. `app/validation.py` checks the CSV and returns typed rows with integer-cent revenue. `app/scheduler.py` validates dependencies and schedules ready async tasks without knowing consulting-specific names. `app/workflows.py` defines the three simulations, and `app/runs.py` owns admission, the in-memory registry, background work, and local event logs.

Each `TaskSpec` names an async function, its direct dependency IDs, and a positive timeout (30 seconds by default). Kahn's topological sorting algorithm rejects invalid graphs before any task starts. Tasks receive copies of successful direct dependency outputs and return finite JSON objects up to 64 KiB. Replacing the predefined workflow does not require changing scheduler code.

This separation lets later phases replace simulations with real tools and AI while retaining the scheduler. Phase 3 requires explicit approval before work begins.
