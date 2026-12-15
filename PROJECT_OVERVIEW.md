# AI Agent Orchestration Engine
## Final MVP Project Blueprint — Consulting Analyst

**Version:** 1.1  
**Project Type:** AI Infrastructure / Backend Software Engineering  
**Development Approach:** Codex-assisted, with an emphasis on understanding architecture and technical decisions  
**Status:** Phases 1–3 complete and verified; Phase 4 not started and awaiting approval

### Plan at a glance

- One local FastAPI backend, a reusable DAG scheduler, and three specialized AI agents.
- Analyst and Visualizer run concurrently in separate Docker tool containers; Writer waits for both.
- Python calculates metrics and creates charts; Gemini interprets summaries and drafts report content.
- Use Gemini's free API with no paid billing or paid fallback. Use synthetic or public demonstration data.
- Implement and test one phase at a time, with explicit approval before each phase.

---

## 1. Project Overview

### What are we building?

An **AI Agent Orchestration Engine** that coordinates specialized AI agents to complete complex tasks.

For our first application, we are building an **AI Consulting Analyst**.

A user uploads a supported sales dataset and requests a business analysis. Our engine automatically coordinates three specialized agents to analyze the data, generate visualizations, and prepare a consulting report. The MVP demonstration uses synthetic or public data.

The engine manages dependencies, concurrent execution, Docker isolation, execution logs, and failures.

### The problem we're solving

Business consultants often perform repetitive analytical tasks:

- Examining sales spreadsheets.
- Identifying trends and problems.
- Creating charts to explain findings.
- Turning results into reports and recommendations.

These tasks can involve separate operations, some of which can happen simultaneously.

**Our solution:** A reusable orchestration engine that coordinates AI agents to complete these operations automatically.

### Our primary engineering goal

The consulting application is our first use case. The main engineering achievement is creating a system that can coordinate different AI agents without rewriting its underlying scheduler.

---

## 2. What the User Will Experience

### Example scenario

A consulting team receives sales data from a client.

The user opens FastAPI's built-in browser interface at:

`http://localhost:8000/docs`

They upload `sales.csv` and submit the following request:

> Analyze this company's sales performance. Identify revenue trends, compare products and regions, create visualizations, and produce a consulting report with actionable recommendations.

The engine processes the request and produces:

1. A business performance analysis.
2. Visualizations of the sales data.
3. A structured consulting report.
4. Execution logs showing how the agents completed the workflow.

The user downloads a report package containing the findings and charts.

**No custom frontend is required.**

---

## 3. The Three AI Agents

We will build exactly three specialized agents.

### Agent 1 — Data Analyst

**Responsibility:** Analyze business performance.

Receives the uploaded dataset and uses Python data-processing tools to calculate:

- Total revenue.
- Monthly revenue trends.
- Revenue by product.
- Revenue by region.
- Best- and worst-performing categories.

The AI receives calculated summaries and category names, not individual CSV rows, and interprets those results to identify meaningful findings.

**Output:** Structured business insights and calculated metrics.

### Agent 2 — Data Visualizer

**Responsibility:** Create business visualizations.

Uses the same validated dataset to generate:

- Revenue-over-time line chart.
- Revenue-by-product bar chart.
- Revenue-by-region bar chart.

Python generates these three fixed chart types. Gemini writes grounded chart descriptions; AI chart selection is outside the MVP. Both Docker tools share calculation code so their totals agree without depending on each other's execution.

**Output:** PNG chart images and chart descriptions.

### Agent 3 — Report Writer

**Responsibility:** Combine the previous agents' findings.

Receives the completed analysis and visualizations.

Creates a professional consulting report containing:

- Executive summary.
- Key performance indicators.
- Business findings.
- Charts and explanations.
- Actionable recommendations.
- Data limitations.

**Agent output:** Structured report sections referencing validated metrics and chart IDs. In Phase 5, Python renders these sections into `report.md`, a readable Markdown document with linked charts and authoritative numerical values.

For the MVP, we will package the report and charts into a downloadable ZIP file. PDF export is a future enhancement.

### How agents work

The agents do not require three separately trained AI models.

We use one Gemini model and give each agent different instructions, inputs, and structured output requirements. An agent is an ordinary Python function with an AI request and validated inputs/outputs; no agent framework or autonomous tool loop is required.

All three agents are coordinated by our Python orchestration engine.

---

## 4. System Architecture

Our system has three main parts.

| Component | Purpose |
|---|---|
| FastAPI | Receives user requests and returns results |
| Orchestration Engine | Determines which agents execute and when |
| Docker Execution Engine | Runs data-processing tools with restrictions |

### Workflow

**Step 1 — User submits data**

FastAPI receives the CSV and the requested analysis.

**Step 2 — Dataset validation**

Python checks the file's structure, size, columns, and values.

Invalid files are rejected with understandable error messages.

**Step 3 — Build the DAG**

The engine creates a predefined workflow:

- Agent 1 and Agent 2 have no dependencies on each other.
- Agent 3 depends on both agents.

**Step 4 — Concurrent execution**

Agent 1 and Agent 2 begin their work concurrently using Python's `asyncio`.

Their data-processing tools execute in separate Docker containers.

**Step 5 — Dependency management**

The orchestrator waits until both upstream agents complete successfully.

Agent 3 then receives their outputs and generates the report.

**Step 6 — Return results**

FastAPI provides the report, charts, and execution status.

### Why use a DAG?

A Directed Acyclic Graph represents task dependencies.

The engine uses topological sorting to validate a permissible execution order, then schedules independent tasks concurrently.

Although the first workflow is fixed, the DAG scheduler will support adding other predefined workflows later.

### Runtime and capacity

- Run the backend inside WSL2, using Docker Desktop for Linux tool containers. WSL2 and Docker Desktop are already configured; verify Python and Docker connectivity during the relevant phases.
- Use one backend process and one server worker, bound to localhost.
- Accept one active run at a time. Reject additional submissions with a clear busy response; do not add a queue.
- Keep task scheduling independent of consulting logic: tasks have IDs, dependencies, and an asynchronous execution function. Reject duplicate IDs, unknown dependencies, and cycles before starting work.
- Keep blocking Docker operations outside the `asyncio` event loop so they cannot freeze polling or serialize independent tasks.
- The backend performs bounded CSV validation; all sales aggregation and chart generation run through approved Docker tools.

---

## 5. How Docker and Operating Systems Fit In

Docker is a required part of the MVP.

Our goal is not to build an operating system. Instead, we will use Linux operating-system features to control task execution.

### Docker's responsibility

Data-processing tools run inside temporary Docker containers rather than directly in our main backend process.

Each execution receives restrictions:

| Resource | Starting restriction |
|---|---|
| CPU | 0.5 CPU |
| Memory | 256 MiB |
| Execution time | 30-second timeout |
| Network | Disabled |
| Filesystem | Read-only root and input; dedicated writable output and bounded scratch space |
| Permissions | Non-root execution |
| Lifecycle | Container removed after execution |

These are initial limits for testing, not fixed performance requirements.

The main backend performs Gemini API calls outside Docker. Containers receive only the inputs needed for their tools, never AI API keys, unrelated run directories, or the Docker socket. Use only fixed, approved scripts; do not execute AI-generated code.

Verify limits through container inspection and focused execution tests. Adjust the initial limits only when measured tests justify it. On timeout, explicitly stop and remove the container; timing out a Python wait alone does not terminate Docker work.

### Operating systems concepts demonstrated

- **Processes:** Running tools as separate OS processes.
- **Concurrency:** Managing overlapping work.
- **Isolation:** Separating tool execution environments.
- **Resource management:** Restricting CPU and memory.
- **Filesystem security:** Controlling file access.
- **Process lifecycle:** Starting, monitoring, and terminating tasks.

### Why this matters

If a processing task crashes, exceeds its memory limit, or runs too long, the engine records the failure and stops the affected execution.

The entire backend should not crash because one tool failed.

Docker provides useful isolation, although it is not a perfect security boundary for arbitrary malicious code.

---

## 6. Technology Stack

We will use the smallest technology stack that meets the MVP requirements.

| Technology | What we're using it for |
|---|---|
| Python | Main programming language |
| FastAPI | Backend API and user interaction |
| Pydantic | Validating requests and agent outputs |
| Asyncio | Concurrent agent scheduling |
| Docker | Isolated tool execution |
| Linux / WSL2 | Operating-system environment |
| Pandas | Reading and analyzing CSV data |
| Matplotlib | Generating charts |
| Gemini free API | Powering the three agents without additional spending |
| Pytest | Automated software testing |
| Git / GitHub | Version control |

We only need one AI provider for the MVP.

### AI access, privacy, and cost

- Firm budget: zero additional spending. Use a Gemini project without paid billing attached, and never fall back to a paid model/provider.
- Verify account/region eligibility and choose one free-tier model supporting the required structured outputs before Phase 4. Exact model and SDK versions remain implementation-time decisions.
- Make at most one generation request per agent, with bounded input/output sizes, a starting 60-second API timeout, and automatic retries disabled.
- Quota exhaustion, provider errors, refusals, timeouts, and invalid outputs produce clear failures. Free-tier availability is an external prerequisite, not a guarantee of unlimited service.
- Send calculated summaries, category names, and the optional goal to Gemini. Never send individual CSV rows or API keys in prompts or logs. Store the key only in backend configuration excluded from version control and report packages.
- Use synthetic/public data for the MVP. Free-tier inputs may be used to improve Google products; transmitting aggregates does not make sensitive labels safe.

Provider references: [Gemini billing and free-tier eligibility](https://aistudio.google.com/docs/billing), [structured outputs](https://aistudio.google.com/docs/structured-output). Recheck these before integration.

### Technologies we will NOT add yet

- React or Next.js frontend.
- Redis task queues.
- PostgreSQL.
- MCP integrations.
- Agent memory.
- Dynamic AI-generated workflows.
- Multiple AI model providers.
- Cloud deployment.
- User authentication.
- Arbitrary code generated and executed by AI.

These can be added after the MVP is functional.

---

## 7. MVP Input and Output

### Input

For simplicity, our first workflow supports one CSV sales dataset with these required columns:

| Column | Example |
|---|---|
| `date` | 2026-01-15 |
| `product` | Laptop |
| `region` | West |
| `revenue` | 1200 |
| `units_sold` | 2 |

The user can optionally supply an analysis goal. It changes the emphasis of explanations within the supported sales analysis; it cannot create workflows, tools, or extra calculations.

### CSV contract

- UTF-8, comma-separated CSV with exactly the five documented headers, each present once, in any order. Reject malformed records and empty datasets.
- Dates must be valid calendar dates in `YYYY-MM-DD` format. Product and region labels must be nonblank; missing required values are rejected.
- Revenue must be a nonnegative plain decimal with at most two decimal places, no larger than 1,000,000,000,000.00 per row. Parse money into integer cents to avoid floating-point rounding artifacts. Reject signs, exponents, non-finite values, currency symbols, and thousands separators.
- `units_sold` must be an ASCII nonnegative integer no larger than 9,223,372,036,854,775,807 per row. Zero revenue and zero units are accepted. Bound numeric strings before integer conversion so extreme inputs fail clearly.
- Each row's revenue is already its total: revenue `1200` and units `2` means `1200` total. Retain identical-looking rows; do not silently deduplicate.
- Assume one currency per dataset, with no conversion or refunds. The CSV cannot prove this assumption; document it as a user responsibility. If currency is unspecified, label values without inventing a currency symbol.
- Starting limits: 5 MiB per file, 10,000 data rows, 50 products, 20 regions, and 120 distinct observed months. Reject inputs exceeding these bounds rather than silently truncating them.
- The 5 MiB rule limits accepted dataset contents; multipart parsing may receive and spool a file before endpoint validation. It is not a total HTTP ingestion or temporary-disk limit for this local service.
- Reject unsupported inputs rather than guessing or repairing values. Use generated storage names so uploaded filenames cannot control paths.

### Calculation rules

- Sum row revenue for total, observed calendar month, product, and region metrics; sort months chronologically.
- Include all tied best/worst product and region categories, with stable label ordering. A zero-revenue dataset is valid.
- Do not infer zero sales for missing months or claim growth where a comparison period is absent or its revenue is zero. State these limitations when relevant.

### Output

A completed workflow creates:

`report.md` — Consulting report.

`charts/` — Generated PNG charts.

`metrics.json` — Verified numerical metrics.

`logs.jsonl` — Execution event records.

`report_bundle.zip` — Downloadable report package.

Python owns verified metrics and chart data. AI findings reference known metric IDs, chart descriptions reference known chart IDs, and the renderer inserts authoritative numerical facts and paths. Reject unknown references.

Schema validation verifies response structure and reference validity; it does not prove that every narrative statement is true. Automated tests verify calculated and rendered numerical facts; the real demonstration also requires human review of interpretations and recommendations. Do not claim that correlations establish causes.

The ZIP contains the report, charts, metrics, and a log snapshot taken before packaging completes. The logs endpoint remains authoritative for subsequent packaging/completion events. Exclude the uploaded CSV and secrets from the package.

---

## 8. Backend API

We need four endpoints.

| Endpoint | Function |
|---|---|
| `POST /runs` | Upload CSV and start analysis |
| `GET /runs/{run_id}` | Check progress and retrieve results |
| `GET /runs/{run_id}/logs` | View execution logs |
| `GET /runs/{run_id}/download` | Download completed report package |

A run will have a unique ID and a status.

Possible statuses include:

- `pending`
- `running`
- `completed`
- `failed`
- `timed_out`

Individual agent statuses will also be recorded.

Agents use the same states plus `skipped` when a prerequisite fails. A successful workflow proceeds from `pending` to `running` to `completed`; errors terminate it as `failed` or `timed_out`.

### Failure and cleanup policy

- No automatic retries or user-facing cancellation in the MVP.
- When a task fails or times out, let already-running independent tasks finish within their own timeouts. Skip descendants whose prerequisites did not succeed.
- Mark the run terminal only after started tasks settle and container cleanup is attempted. Record cleanup failures explicitly; never silently claim successful cleanup.
- Use `failed` if any non-timeout error occurs, including packaging or cleanup errors. Otherwise use `timed_out` if any task times out. Skip report generation after an upstream failure and withhold successful downloads.
- After Phase 5, a run becomes `completed` only after its ZIP has been created successfully. Earlier phases demonstrate only their documented intermediate outputs.

### API behavior by phase

- Phase 1: `POST /runs` validates only. Return `200` with `valid: true` and `execution_started: false`; do not invent a pending run or run ID.
- Phase 2 onward: successful `POST /runs` returns `202` with a run ID and starts the current workflow implementation. Status and logs endpoints become available in Phase 2; download is added in Phase 5.
- Return `413` for oversized uploads, `422` for invalid datasets, `409` when a run is already active or a requested package is not ready, and `404` for unknown run IDs.
- Record JSONL events with UTC timestamps, run/task IDs, state changes, and sanitized error details. Do not log raw CSV contents, full prompts/responses, or credentials.

To keep implementation simple, the MVP uses local files for results and logging. We will not introduce a database or distributed job queue.

Runs execute within the local backend process, so reliable recovery after a server restart is outside our initial scope.

The in-memory registry is lost on restart. Previous artifacts remain on disk until manually deleted but are not rediscovered through the API. Use a generated directory per run; automated retention and persistent recovery are future work. Graceful shutdown must settle/stop active work and clean up owned containers; forced-crash recovery is not promised.

---

## 9. Development Roadmap

### Phase 1 — Basic Project Foundation

**Build:**
- Python project structure.
- FastAPI application.
- CSV validation.
- Sample sales dataset.

**Success condition:** We can upload a CSV through FastAPI and validate its contents.

### Phase 2 — Orchestration Engine

**Build:**
- A DAG data structure.
- Topological sorting.
- Dependency tracking.
- Concurrent execution using `asyncio`.
- Agent execution statuses.

Initially, we will use simulated agents to test the orchestration logic without spending money on AI API calls.

**Verified Phase 2 implementation:** `app/scheduler.py` validates and schedules generic task definitions; `app/workflows.py` supplies the three simulated roles; `app/runs.py` owns single-run admission, status, and local JSONL events. Uploads return HTTP 202 with a run ID, and status/log endpoints expose progress. A completed Phase 2 run is explicitly simulated and produces no real analysis, chart, report, or download package.

**Success condition:** Two independent simulated agents run concurrently, and a dependent third agent starts only after both finish.

### Phase 3 — Docker Execution Engine

**Build:**
- A Docker image containing Python data-processing tools.
- Deterministic sales metrics and the three required PNG charts, tested against a known dataset.
- Container creation and cleanup.
- CPU and memory restrictions.
- Filesystem permissions.
- Execution timeouts.
- Output and error collection.

**Success condition:** Real metrics and charts are produced in separate restricted containers, expected values match the sample dataset, and runaway executions are terminated and cleaned up.

**Verified Phase 3 implementation:** The default workflow now runs fixed Pandas/Matplotlib tools from `org-consult-tools:phase3` in separate restricted containers. A canonical validated input is retained under `runs/<run_id>/input/`; metrics, three PNGs, per-tool audits, and logs remain local. Status identifies `execution_mode: docker_tools`, `ai_enabled: false`, and `writer_simulated: true`. Writer only checks agreement between tool results; AI interpretation, report rendering, ZIP packaging, and downloads remain later phases. Actual Docker tests cover resource enforcement, filesystem/network restrictions, failure cleanup, and both Linux and Windows-backed project directories.

### Phase 4 — Real AI Agents

**Build:**
- Data Analyst.
- Data Visualizer.
- Report Writer.
- Agent-specific prompts.
- Structured input and output validation.
- One eligible Gemini free-tier model, no paid billing, bounded calls, and explicit quota/provider error handling.

Connect the agents to the existing scheduler.

**Success condition:** A synthetic/public sales dataset travels through all three real Gemini agents and produces validated findings, chart descriptions, and structured report content using the Phase 3 tools. Markdown rendering and ZIP delivery remain Phase 5 work.

### Phase 5 — Final Report Generation

**Build:**
- Consulting report template.
- Chart references.
- Markdown report generation.
- Downloadable ZIP package.

**Success condition:** The user can submit a request and download a report with actual analysis and visualizations. Use the existing Phase 3 metrics/charts and Phase 4 report content; this phase adds rendering, packaging, and download behavior.

### Phase 6 — Testing and Documentation

**Build:**
- Final regression and full workflow integration tests, extending the tests already written in every earlier phase.
- README and architecture documentation.

**Success condition:** The complete workflow operates reliably and can be reproduced from setup instructions.

Detailed phase tasks and testable acceptance criteria live in [DEVELOPMENT_PHASES.md](DEVELOPMENT_PHASES.md). Update both documents together when changing phase scope.

---

## 10. Testing Requirements

Before calling the MVP complete, these tests must pass.

| Test | Expected result |
|---|---|
| Valid CSV | Accepted and processed |
| Invalid CSV | Rejected with clear error |
| DAG cycle | Rejected |
| Independent agents | Execute concurrently |
| Dependent agent | Waits for upstream results |
| Docker CPU and memory restrictions | Configured and verified |
| Timeout | Container terminated |
| Agent failure | Recorded; dependent work skipped |
| Report validation | Authoritative rendered values match metrics; references resolve; narrative reviewed |
| Gemini quota/provider failure | Clear failed run; no automatic retry or paid fallback |
| Concurrent submissions | Only one workflow admitted; additional submissions receive busy response |
| End-to-end workflow | Produces report and charts |

Use mocked Gemini responses for repeatable automated tests, actual Docker for container integration tests, and real free-tier Gemini calls for the integration demonstration. Docker-dependent phase checks must actually run; skipped Docker tests do not establish phase completion. Write and run each phase's tests during that phase, rather than deferring them to Phase 6.

---

## 11. MVP Completion Criteria

The MVP is complete when we can demonstrate the following:

1. Open FastAPI's documentation page.
2. Upload a sample sales CSV.
3. Submit the consulting analysis request.
4. Observe two specialized agents executing concurrently.
5. Verify that data-processing tools run in isolated Docker containers.
6. Observe the third agent waiting for required results.
7. Retrieve execution logs and statuses.
8. Download a consulting report with meaningful findings and charts.
9. Run the automated test suite successfully.

The entire demonstration must be functional, not simulated.

---

## 12. Scope After the MVP

Once the core system is finished, possible expansions include:

**Consulting improvements**
- PDF reports.
- PowerPoint presentations.
- Excel uploads.
- Additional business analysis workflows.

**Orchestration improvements**
- Dynamic task decomposition.
- Custom agent creation.
- Human approval checkpoints.
- Multiple execution environments.

**Infrastructure improvements**
- Redis queues.
- PostgreSQL.
- Job cancellation and retries.
- Cloud deployment.
- Persistent workflow recovery.

None of these is required for the first resume-ready release.

---

## 13. Why This Is a Strong Software Engineering Project

The project demonstrates several areas of computer science in one cohesive application.

**Data structures and algorithms:** DAGs, topological sorting, and dependency scheduling.

**Backend engineering:** API design, input validation, state management, and error handling.

**Operating systems:** Processes, Linux isolation, memory constraints, and resource management.

**Concurrency:** Coordinating independent operations with asynchronous Python.

**AI systems:** Specialized agents, model APIs, structured outputs, and multi-agent coordination.

**Software testing:** Unit, integration, concurrency, and failure tests.

Most importantly, the project has a genuine use case and a clear demonstration of its engineering capabilities.

---

## 14. Final Project Definition

**Project Name:** AI Agent Orchestration Engine

**MVP Application:** AI Consulting Analyst

**Problem:** Business analysis and reporting involve multiple repetitive tasks that can be coordinated and partially executed concurrently.

**Solution:** Build a Python orchestration engine that manages three specialized AI agents to analyze sales data, create visualizations, and produce structured consulting reports.

**Core Technical Features:**
- DAG-based dependency management.
- Topological sorting.
- Concurrent agent execution.
- Docker-isolated data-processing tools.
- CPU, memory, filesystem, and timeout restrictions.
- FastAPI backend.
- Execution status and error logging.
- Automated testing.

**First Deliverable:** A working backend that transforms a supported sales CSV into a downloadable consulting analysis report.

**Long-Term Vision:** Extend the same engine to coordinate other AI workflows without rebuilding its orchestration infrastructure.

**Engineering Principle:** Build the simplest implementation that proves the architecture works. Add complexity only when it solves an actual limitation.

---

### Final Decision

We are building **a reusable AI orchestration engine, demonstrated through an automated consulting analyst**.

The consulting report is the user-facing product. The orchestration scheduler and isolated execution infrastructure are the main software engineering achievements.

Our first implementation milestone is Phase 1 only: the FastAPI foundation, CSV validation, sample data, and tests. Phase 2 introduces the DAG scheduler with simulated agents, Phase 3 adds Docker and deterministic tools, and Phase 4 adds real Gemini calls. Each phase requires separate approval before implementation.
