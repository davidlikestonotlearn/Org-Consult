# AI Agent Orchestration Engine — Development Roadmap

**MVP:** AI Consulting Analyst  
**Status:** Phases 1–3 COMPLETE; Phases 4–6 NOT STARTED  
**Planning review:** 2026-12-14

The product turns one supported sales CSV into a consulting report. Its core features are a reusable DAG scheduler, concurrent agents, restricted Docker tools, and three real AI roles. PROJECT_OVERVIEW.md defines the architecture and complete input contract.

Phases 1–3 were explicitly approved, implemented, tested, and independently reviewed. Phase 4 requires separate approval before implementation begins. Verified results are recorded in PROGRESS.md.

## Phase 1 — Project Foundation

**Status:** COMPLETE — 2026-12-14

### Tasks
- [x] Set up a simple Python project, FastAPI application, and pytest.
- [x] Implement CSV upload and strict validation using the overview's input contract.
- [x] Add a synthetic sales fixture with known expected metrics.
- [x] Write and run Phase 1 tests.

### Acceptance criteria
- FastAPI launches and its documentation page accepts a CSV upload.
- A valid upload to `POST /runs` returns HTTP 200 with `valid: true` and `execution_started: false`. This temporary Phase 1 contract creates no run ID, fake pending run, scheduler execution, Docker execution, or AI request.
- Required columns, date/value rules, and nonnegative revenue and units are enforced. The single-currency assumption is documented as a user responsibility because this CSV has no currency column. Revenue uses exact cents with at most two decimal places and a documented magnitude bound to prevent overflow. Identical rows remain separate records.
- Initial limits are enforced: 5 MiB, 10,000 data rows, 50 products, 20 regions, and 120 observed calendar months.
- Tests cover valid data, empty input, malformed CSV, missing or duplicate headers, invalid dates, blank required values, invalid or negative numbers, fractional units, excess revenue precision, and exceeded limits. Errors identify the relevant field or row where applicable.
- All Phase 1 tests pass without Docker or an AI account.

**Learning:** Backend structure, APIs, validation, and repeatable tests.

## Phase 2 — DAG Orchestration Engine

**Status:** COMPLETE — 2026-12-14

### Tasks
- [x] Implement named tasks, dependency IDs, topological validation, and concurrent scheduling with asyncio.
- [x] Add three simulated agents and pass outputs to dependent tasks.
- [x] Add run/task states, local event logs, and status/log endpoints.
- [x] Write and run scheduler and API tests.

### Acceptance criteria
- Valid input to `POST /runs` now returns HTTP 202 with a run ID and starts a simulated workflow, replacing Phase 1's validation-only response.
- `GET /runs/{run_id}` exposes run/agent states and `GET /runs/{run_id}/logs` exposes events. Unknown IDs return 404.
- One run is admitted at a time. A second submission while it is active returns 409; there is no waiting queue.
- Cycles, duplicate task IDs, and unknown dependency IDs are rejected before tasks start.
- An event/barrier-based test proves Analyst and Visualizer both start before either is allowed to finish. Writer starts only after both succeed. The test does not depend on fragile elapsed-time thresholds.
- A second predefined graph runs through the same scheduler without changing scheduler code.
- Run states are `pending`, `running`, `completed`, `failed`, and `timed_out`. Agent states additionally include `skipped` for blocked descendants.
- On failure, descendants are skipped and already-running independent siblings finish. The run becomes terminal after active work settles and cleanup is attempted. Non-timeout task, cleanup, or packaging errors take precedence as `failed`; a timeout alone yields `timed_out`. Cleanup errors are recorded rather than leaving the run active indefinitely.
- Polling remains responsive. Logs record starts, finishes, failures/timeouts, and skips without secrets or raw CSV rows.
- All Phase 2 tests pass using simulated agents.

**Learning:** Graph algorithms, concurrency, dependency management, and state transitions.

## Phase 3 — Docker Tools and Execution Engine

**Status:** COMPLETE — 2026-12-14

### Tasks
- [x] Build a Python tool image with Pandas and Matplotlib.
- [x] Implement deterministic metrics and the three required PNG charts, sharing calculation code.
- [x] Run analysis and visualization in separate temporary containers without blocking API polling.
- [x] Add restrictions, output/error collection, timeouts, cleanup, and real Docker integration tests.

### Acceptance criteria
- A known fixture produces exact total/monthly/product/region metrics and valid, nonempty PNGs for monthly, product, and region revenue.
- Analysis and visualization run independently in separate containers; shared calculation rules yield matching aggregates without an agent dependency.
- Initial tool limits are 0.5 CPU, 256 MiB memory, and a 30-second execution timeout. These provisional limits may be adjusted with measured evidence recorded in the documentation.
- Tests inspect and exercise non-root execution, disabled networking, a read-only root filesystem, read-only input, bounded writable scratch space, and a dedicated writable output directory per tool.
- Containers receive no AI keys, Docker socket, or unrelated host directories. Input modification and writes outside permitted locations fail.
- Timeouts terminate and remove the container. Success, tool errors, and controlled tool crashes also leave no execution containers behind. Graceful backend shutdown attempts cleanup; forced-crash recovery remains outside scope.
- CPU/memory settings are inspected; an intentionally memory-exceeding fixture demonstrates enforcement and useful failure evidence without crashing the backend.
- Captured errors are understandable and status polling remains responsive.
- All Phase 3 tests pass against actual Docker. Missing Docker is an unmet prerequisite, not a successful isolation check.
- Chart generation and artifact cleanup also pass on the project's actual Windows-backed filesystem, not only WSL Linux temporary directories. Category labels are rendered literally, including dollar signs.

**Learning:** Processes, Docker, filesystems, resource limits, and deterministic tools.

## Phase 4 — AI Agent Integration

**Status:** NOT STARTED

### Tasks
- [ ] Verify an eligible Gemini free-tier model supports the chosen structured-output schema.
- [ ] Build Analyst, Visualizer, and Writer roles with validated inputs/outputs.
- [ ] Connect them to the DAG and Docker tools.
- [ ] Add provider/quota/timeout/invalid-output handling, mocked tests, and a real free-tier demonstration.

### Acceptance criteria
- The configured Google AI account/project has no linked paid billing. Verify free eligibility, quotas, model availability, and structured-output support before real calls; record the model and verification date.
- No paid fallback, alternate paid provider, automatic retry, or autonomous agent loop is introduced. If free access is unavailable, document the blocker rather than enabling billing.
- Exactly three roles use at most one model request each per run, with a 60-second API timeout per request and configured output bounds.
- Analyst and Visualizer run concurrently using their own Docker tools. Writer waits for both validated outputs and requires no tool container.
- Only synthetic/public demonstration data is supported. Prompts contain bounded calculated aggregates and necessary labels, never raw CSV rows. API keys stay in the backend and out of prompts, artifacts, and logs.
- Schemas and metric/chart references are validated. Unknown references, malformed outputs, unsupported chart requests, provider failures, quota exhaustion, and timeouts cannot yield a successful downstream report.
- Mocked tests cover valid/invalid responses, call limits, dependencies, provider errors, and timeouts without spending.
- A real free-tier run produces grounded findings, chart descriptions, and structured report content through all three roles. Quota blocks are documented; mocks alone do not satisfy this demonstration criterion.
- All Phase 4 automated tests pass. Markdown rendering and packaging remain Phase 5 work.

**Learning:** Model APIs, bounded roles, structured outputs, and grounded interpretation.

## Phase 5 — Consulting Report and Download

**Status:** NOT STARTED

### Tasks
- [ ] Render structured content using a Markdown template.
- [ ] Insert verified KPIs, chart references, recommendations, and limitations.
- [ ] Package artifacts, implement download, and write/run report, archive, and API tests.

### Acceptance criteria
- `report.md` has an executive summary, KPIs, findings, three linked charts with explanations, actionable recommendations, and data limitations.
- KPI values and supported quantitative statements come from verified metrics/references rather than arbitrary AI-generated numbers. Tests check exact fixture values and reject unknown references. Narrative grounding is reviewed separately; schema validation does not prove all prose true.
- Relative chart links resolve in the extracted package.
- `report_bundle.zip` contains `report.md`, `metrics.json`, `charts/` PNGs, and `logs.jsonl`, excluding the input CSV, API keys, and temporary files.
- Application-controlled archive paths contain no absolute paths or traversal segments.
- The bundled log is a documented snapshot through successful report rendering, before archive creation and final completion. The logs endpoint also includes later packaging/completion events.
- `GET /runs/{run_id}/download` returns the completed ZIP; unknown IDs return 404 and unfinished/failed/timed-out runs return 409.
- A run becomes `completed` only after package creation succeeds. Packaging errors mark it failed and are logged.
- All Phase 5 tests pass, including end-to-end execution using real Docker and mocked AI.

**Learning:** Report rendering, artifact integrity, ZIP files, and API delivery.

## Phase 6 — Final Verification and Documentation

**Status:** NOT STARTED

### Tasks
- [ ] Run all regression tests and resolve defects within MVP scope.
- [ ] Verify dependencies, concurrency, Docker restrictions, failures, and timeouts together.
- [ ] Write README setup, architecture, test, and demonstration instructions.
- [ ] Perform the final real free-tier demonstration.

### Acceptance criteria
- All automated tests pass, including real-Docker/mocked-AI end-to-end tests. Tests are added during every earlier phase, not postponed until Phase 6.
- A real free-tier demonstration uploads the synthetic/public fixture, runs all three roles, shows overlapping upstream execution and Writer dependency, and downloads a readable report with correct metrics/charts.
- Setup and tests are reproducible from the README, covering the chosen Windows/WSL2 arrangement, Docker, environment settings, and Gemini eligibility.
- Documentation explains one-process/one-active-run operation, local retention/manual deletion, no restart recovery, free-tier limits, CSV assumptions, and the limits of AI narrative verification.
- Logs demonstrate graph execution, concurrency, isolation, state transitions, and failure handling without secrets or raw rows.
- Every final MVP feature has test evidence and remaining limitations are documented.

**Learning:** Integration testing, debugging, reproducibility, and explaining decisions.

## Development Rules

1. Implement one approved phase at a time; never advance without approval.
2. Read PROJECT_OVERVIEW.md, this roadmap, AGENTS.md, and PROGRESS.md before phase work.
3. Keep code simple; use developer/reviewer agents when useful and supported.
4. Write/run meaningful tests during every phase and record actual results in PROGRESS.md.
5. Explain important decisions in beginner-friendly language.
6. Once a local Git repository exists, commit verified phase work locally. Publishing or pushing to GitHub requires separate authorization.
7. Update PROGRESS.md after verified work. Documentation approval does not authorize implementation.

## Final MVP and Deferred Scope

The finished backend accepts the supported CSV, coordinates three AI roles using a reusable concurrent DAG, runs fixed tools in restricted Docker containers, records execution, and provides a downloadable consulting report. Reproducible setup and passing tests are part of the deliverable.

Custom frontends, PDF/PowerPoint/Excel support, arbitrary generated code, dynamic workflows, agent memory, MCP, multiple providers, databases, Redis, queues, retries, user cancellation, cloud deployment, authentication, and restart recovery remain outside the MVP.

