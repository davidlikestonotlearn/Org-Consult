# AI Agent Orchestration Engine

The backend validates a supported sales CSV, runs real analysis/chart tools in separate restricted Docker containers, and exposes progress, calculated metrics, and local artifact paths. The reusable DAG scheduler starts Analyst and Visualizer concurrently, then runs a simulated Writer after both succeed. AI interpretation and downloadable reports belong to later phases. Architecture and phase acceptance criteria are in [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md) and [DEVELOPMENT_PHASES.md](DEVELOPMENT_PHASES.md).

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

### Docker setup and tool image

Start Docker Desktop on Windows. Under **Settings → Resources → WSL Integration**, enable **Ubuntu**. This grants programs inside Ubuntu access to the Docker engine; the project owner explicitly approved this setting during Phase 3 setup. Open a new Ubuntu terminal after enabling integration, return to the project directory, and activate the environment. A new terminal also picks up Docker group access.

Upgrade an existing checkout's project dependencies and build the local tool image:

```bash
source .venv/bin/activate
python -m pip install -e '.[dev]'
docker version
docker build --tag org-consult-tools:phase3 .
```

`docker version` should show both Client and Server. The image build downloads Python, Pandas, and Matplotlib; later tool executions have networking disabled. Pandas and Matplotlib are installed only in the image, while the backend uses the Docker Python client. Rebuild the image whenever `tools/`, `Dockerfile`, or `requirements-tools.txt` changes. The restricted build context excludes datasets, runs, virtual environments, Git history, and environment files.

For normal use, activate the existing environment and start the server:

```bash
source .venv/bin/activate
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Use one server process/worker. Stop an old server with Ctrl+C and restart from the new Ubuntu terminal to load the Phase 3 code. Keep Docker Desktop running. No AI account, API key, or paid service is needed for Phase 3; real AI begins in Phase 4.

## Upload, check progress, and read logs

Open [the API documentation](http://localhost:8000/docs), expand `POST /runs`, select **Try it out**, choose `sample_data/sales.csv`, and execute. A valid upload returns **HTTP 202 Accepted** with a generated `run_id`, status, row count, and `execution_mode: "docker_tools"`. It also reports `simulated: false`, `ai_enabled: false`, `writer_simulated: true`, and `report_ready: false`: the tools are real, while Writer is still a placeholder. Copy the ID into `GET /runs/{run_id}` to see progress/results and `GET /runs/{run_id}/logs` to see events. Both GET endpoints have their own **Try it out** buttons.

The three tasks form this predefined workflow:

```mermaid
flowchart LR
    A[Analyst: Docker metrics] --> W[Writer: simulated]
    V[Visualizer: Docker charts] --> W
```

Analyst and Visualizer start concurrently in different containers. Each reads the same validated CSV and independently calculates metrics using shared code. Analyst saves metrics; Visualizer saves matching metrics and three PNG charts. Writer starts after both succeed and verifies their metrics agree. A `completed` Phase 3 run means the tools finished and containers were removed; it does not mean an AI-written consulting report is ready.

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
- Events are also stored in generated `runs/<run_id>/logs.jsonl` files. These artifacts are ignored by Git. Tool completion, failure, timeout, and cancellation wait for a container removal attempt before the scheduler releases their work; graceful shutdown settles active work. Cleanup failures are explicit errors, not successful runs.
- If log storage fails, the run finishes as `failed` and diagnostic events remain available in memory. An initial log failure skips execution; a later failure lets already-started work settle before releasing the busy slot.
- The run registry is held in memory. Restarting the backend loses API access to past runs; old event files remain until manually deleted and are not rediscovered. Unknown run IDs return **404**. Download delivery belongs to Phase 5.

The former Phase 1 response was validation-only:

```json
{"valid": true, "execution_started": false, "row_count": 10}
```

Phase 2 replaced that HTTP 200 contract with HTTP 202 and a scheduled run ID; Phase 3 keeps that API shape while making tools real. Uploads use the same strict CSV rules. Uploaded filenames and content types never determine storage paths. A canonical copy of validated data is now stored under the generated run directory for the Docker tools.

### Results on disk

After a completed sample run, inspect these paths inside `runs/YOUR_RUN_ID/`:

```text
input/sales.csv                         canonical validated input
analyst/metrics.json                    exact metrics, including integer cents
analyst/audit.json                      container restrictions and cleanup evidence
visualizer/metrics.json                 independently calculated matching metrics
visualizer/audit.json                   visualizer container audit
visualizer/charts/monthly_revenue.png    revenue over observed months
visualizer/charts/product_revenue.png    revenue by product
visualizer/charts/region_revenue.png     revenue by region
logs.jsonl                             run/task events
```

The status response also includes metrics and relative artifact paths. Open the PNG files from the project folder in Windows File Explorer; an image-serving or download endpoint is not part of Phase 3. Revenue values in JSON are cents: the sample's `total_revenue_cents: 685150` means revenue of 6851.50, with no inferred currency symbol. Retained input and artifacts remain until manually deleted.

### Container restrictions and failures

Each approved tool runs as UID/GID `10001:10001`, with 0.5 CPU, 256 MiB memory and no extra swap, a 30-second tool timeout, no network, a read-only root and input mount, a dedicated writable output mount, and 16 MiB of temporary scratch space. Capabilities are dropped, privilege escalation is disabled, and no API keys, Docker socket, or unrelated host directories enter the container. Float conversion is used only for chart pixels; calculated money and unit totals use Python integers. Labels are rendered literally, including dollar signs.

The backend keeps Docker's blocking calls off the event loop. On timeout or cancellation, it signals the worker and waits for stop/removal; cancelling a Python wait alone is insufficient. Outer DAG task deadlines allow additional Docker/cleanup time. These starting limits were tested rather than silently raised.

Safe error codes such as `docker_unavailable`, `image_missing`, `tool_failed`, `memory_exceeded`, and `cleanup_failed` appear in agent state. Start Docker Desktop or build the image when appropriate. The backend never silently performs analytics on the host as a fallback. Audit files contain inspected settings, IDs, exit/OOM/timing/cleanup evidence, and bounded stdout/stderr byte counts; raw tool output and daemon errors are not exposed in logs or API error messages. Containers provide useful isolation for approved scripts, not a promise to safely execute arbitrary malicious code.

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
python -m pytest -q
```

The full suite includes real Docker tests. Docker Desktop must be running, Ubuntu integration enabled, and `org-consult-tools:phase3` built. Missing prerequisites fail these tests rather than silently skipping them. Tests verify exact metrics, readable charts, inspected limits, actual filesystem/network/scratch restrictions, memory-limit termination, timeouts, crashes, cancellation, and removal. Existing validation/scheduler/API regressions remain included. Concurrency tests coordinate explicit events rather than asserting fragile speed thresholds.

For a fast unit-only check, or the real-container group alone:

```bash
python -m pytest -q -m 'not docker'
python -m pytest -q -m docker
```

Unit-only success does not establish Phase 3 completion. Tests make no AI calls and incur no API charges.

## Synthetic sample reference

`sample_data/sales.csv` is invented public demonstration data: 10 rows, 28 units, three products, two regions, and three observed months. The final two rows are intentionally identical. The real Docker tools now calculate the following reference figures:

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

No currency symbol is inferred. Docker integration tests compare the actual outputs against these reference figures.

## How the foundation works

`app/main.py` exposes upload, status, and logs endpoints. `app/validation.py` validates CSVs. `app/scheduler.py` remains generic and schedules ready tasks. `app/workflows.py` materializes validated input and defines the real tool tasks plus simulated Writer. `app/runs.py` owns admission, registry, and events. `app/docker_engine.py` controls restricted containers and cleanup. Inside the image, `tools/aggregate.py` provides shared exact calculations and `tools/worker.py` generates the metrics/charts using approved fixed commands.

Each `TaskSpec` names an async function, its direct dependency IDs, and a positive timeout (30 seconds by default). Kahn's topological sorting algorithm rejects invalid graphs before any task starts. Tasks receive copies of successful direct dependency outputs and return finite JSON objects up to 64 KiB. Replacing the predefined workflow does not require changing scheduler code.

This separation lets Phase 4 add Gemini interpretation while retaining the scheduler and Docker tools. Phase 4 requires explicit approval before work begins.
