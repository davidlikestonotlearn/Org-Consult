# Project Progress

**Last updated:** 2026-12-14  
**Current stage:** Phases 1–2 complete and verified  
**Authorization:** Phase 2 implementation explicitly approved. Phase 3 awaits separate approval.

## Completed Planning Work

- Reviewed the blueprint, roadmap, project instructions, and installed Interview Skill.
- Completed the architecture interview and planning review with developer/reviewer input.
- Recorded a minimal architecture preserving a reusable DAG, asyncio concurrency, Docker tool isolation, and three real AI roles.
- Resolved phase ordering: deterministic metrics/charts in Phase 3, AI integration in Phase 4, Markdown/ZIP delivery in Phase 5.
- Defined strict CSV validation, one active run, dependency failure behavior, Gemini free-only access, and testable phase criteria.
- The planning stage changed documentation only; implementation began after separate Phase 1 approval.

## Phase 1 Implementation

- Added a minimal installable Python package and FastAPI application: `app/__init__.py`, `app/main.py`, and `app/validation.py`.
- Implemented only multipart `POST /runs`: valid uploads return HTTP 200 with `valid: true`, `execution_started: false`, and `row_count`. No run ID is created and uploads are not saved in the project.
- Added strict UTF-8 CSV validation, exact headers, valid dates, nonblank labels, integer-cent revenue, whole-number units, malformed-quote checks, duplicate preservation, and every documented capacity limit.
- Set explicit per-row numerical bounds: revenue up to 1,000,000,000,000.00 and units up to 9,223,372,036,854,775,807. Oversized numeric strings fail clearly before integer conversion.
- Added `sample_data/sales.csv`: 10 synthetic records across three months, three products, and two regions, including an intentional identical pair. Independently checked reference totals are 6851.50 revenue and 28 units; these are fixture checks, not an application aggregation tool.
- Added pytest coverage in `tests/test_validation.py` and `tests/test_api.py`, dependency/test configuration in `pyproject.toml`, generated-file exclusions in `.gitignore`, and beginner-friendly setup/upload instructions in `README.md`.
- Developer subagent implemented the foundation; an independent Reviewer examined the source, tests, and final dependency/documentation changes. No blocking review findings remain.
- Phase 1 introduced no scheduler, Docker configuration/image, AI integration, persistence, or later-phase endpoints. At its verification boundary, Git had not yet been initialized; the separately authorized publication is recorded below.

## Phase 2 Implementation

- Added `app/scheduler.py`: generic task definitions, Kahn topological validation, dependency-driven asyncio concurrency, direct dependency output passing, per-task deadlines, and task/run outcomes. Duplicate IDs, duplicate dependency edges, unknown dependencies, and cycles are rejected before execution.
- Added `app/workflows.py`: explicitly simulated Analyst and Visualizer run independently; Writer waits for both. Outputs are placeholders labeled `simulated: true`, not business analysis or reports.
- Added `app/runs.py`: atomic one-active-run admission, generated UUIDs, an in-memory registry, strongly held background tasks, ordered off-loop JSONL writes, cached status/events, and graceful shutdown.
- Updated `app/main.py`: validated uploads now return HTTP 202 with a run ID and status/log URLs. Added `GET /runs/{run_id}` and `GET /runs/{run_id}/logs`; unknown IDs return 404 and competing run submissions receive 409.
- Retained all CSV validation rules. Validation runs in a worker thread so CPU-bound parsing does not freeze status polling. Raw uploads are not persisted; default artifacts are cwd-relative `runs/<run_id>/logs.jsonl`, ignored by Git.
- Task failure or timeout skips blocked descendants while independent siblings finish. Non-timeout failure takes precedence over timeout. Logging failures are sanitized, retained in memory, and force a failed run without stranding admission. Completion is published after the final log-write attempt.
- The Reviewer identified a task-local `CancelledError` edge case. Fixed it so task-local cancellation becomes a task failure, independent siblings finish, and descendants skip; genuine outer interruption still propagates after cleanup. Added regression tests and lifespan `try/finally` cleanup.
- Added `tests/test_scheduler.py` and `tests/test_runs.py`, expanded `tests/test_api.py`, and retained `tests/test_validation.py`. Tests use explicit events/barriers to verify overlap and waiting without relying on elapsed-time thresholds.
- Updated package metadata to version 0.2.0 and refreshed its editable installation. No new runtime or test dependencies were added. README now explains the Phase 2 API and how to restart a previously running Phase 1 server.
- No Docker tools, real metrics/charts, Gemini calls, report generation, download endpoint, queue, database, or user-facing cancellation were implemented. These remain in later phases or deferred scope.

## Phase Status

| Phase | Status |
|---|---|
| 1 — Project Foundation | COMPLETE |
| 2 — DAG Orchestration Engine | COMPLETE |
| 3 — Docker Tools and Execution Engine | NOT STARTED |
| 4 — AI Agent Integration | NOT STARTED |
| 5 — Consulting Report and Download | NOT STARTED |
| 6 — Final Verification and Documentation | NOT STARTED |

## Phase 1 Verification

Executed on 2026-12-14 in Ubuntu WSL2 with Python 3.12.3 and a project-local `.venv`.

| Check | Actual result |
|---|---|
| Initial `.venv/bin/python -m pytest -q` | 84 passed, 1 test-client deprecation warning, in 7.47s |
| Final `.venv/bin/python -m pytest -q` | **84 passed in 7.00s**, no warnings |
| `.venv/bin/python -m pip check` | No broken requirements found |
| Real Uvicorn server, `POST /runs` via curl with the sample CSV | HTTP 200; `{"valid":true,"execution_started":false,"row_count":10}` |
| Real server, `GET /docs` | HTTP 200 |
| Independent final code review | Passed; no blocking issues |

The temporary verification server used localhost port 8765 and was stopped after the HTTP checks. The README uses port 8000 for normal development.

Tested packages: FastAPI 0.168.1, Starlette 1.10.0, Pydantic 2.14.4, python-multipart 0.0.34, Uvicorn 0.57.0, pytest 9.2.0, and httpx2 2.18.1. The initial deprecated httpx test dependency was replaced with httpx2, and the full suite was rerun successfully.

Ubuntu had Python but lacked pip/ensurepip support for creating a complete venv. Pip was bootstrapped from its official installer inside the project-local `.venv`; no system packages were installed. The existing environment is ready to activate. README documents the standard `python3-venv` prerequisite for clean setup.

Earlier planning verification: ten documentation checks and independent cross-file review passed. Each later phase must still add and execute its own tests before completion.

## Phase 2 Verification

Executed on 2026-12-14 in the same Ubuntu WSL2 environment with Python 3.12.3. The activation-script repair was also confirmed: sourcing `.venv/bin/activate` resolves the project Python and Uvicorn correctly.

| Check | Actual result |
|---|---|
| Baseline before Phase 2 changes, `python -m pytest -q` | 84 passed in 8.68s |
| Preliminary scheduler tests, `python -m pytest -q tests/test_scheduler.py` | 22 passed in 0.51s; later review regressions included in full suite |
| Full Phase 2 suite, `.venv/bin/python -m pytest -q` | **120 passed in 11.66s**, no warnings |
| `.venv/bin/python -m pip check` after metadata refresh | No broken requirements found |
| Independent final source/test review | Passed; no remaining blocking findings |
| Real server, sample `POST /runs` | HTTP 202; generated run ID, `simulated: true`, row count 10 |
| Real server, immediate competing submission | HTTP 409 |
| Real server, status polling | Observed `running`, then `completed`; all three agents completed |
| Real server, event order | Both upstream starts preceded either completion; Writer started after both completions |
| Real server, logs | HTTP 200; 9 events exactly matched the on-disk JSONL file |
| Real server, unknown status/log IDs and docs | 404 for unknown IDs; `/docs` returned 200 |

The real HTTP smoke test used a separate localhost server on port 8765, leaving the user's port 8000 server untouched. The verification server was stopped afterward. Logs from the synthetic smoke run remain in the ignored `runs/` directory.

## Known Limits

- The 5 MiB rule limits accepted CSV contents. FastAPI parses multipart uploads before endpoint validation and may spool a larger upload to temporary disk. A hard HTTP-ingestion/temp-disk cap is not implemented; this service is local-only. This review finding is documented in README and the overview.
- Currency consistency is a user assumption because the CSV has no currency column.
- Phase 2 runs simulations only. A `completed` run does not contain actual analysis, charts, AI findings, or a report package. There are no unresolved blocking Phase 2 issues.
- Run metadata is in memory and disappears on restart; log files remain until manually deleted but are not rediscovered by the API. Only one process with one worker is supported, and no waiting queue or user cancellation endpoint is provided.

## Next Authorized Boundary

Stop after Phase 2. Wait for explicit approval before Phase 3. The current API starts a simulated workflow and exposes status/logs. Docker tools, real analysis, AI calls, reports, and download delivery have not been started.

WSL2/Python execution was verified for Phase 1. Verify Docker connectivity before Phase 3. Before real AI calls in Phase 4, verify current Gemini free-tier/model eligibility and confirm the configured account/project has no linked paid billing. Do not enable paid access as a fallback.

## Version Control

- After Phase 1 verification, the user explicitly authorized connecting the project to GitHub, committing, and pushing.
- Initialized the local repository on `main` and configured `origin` as `https://github.com/davidlikestonotlearn/Org-Consult.git`.
- The Phase 1 source, tests, sample data, and project documentation are the initial commit contents. Virtual environments, caches, generated package metadata, and local environment files are excluded by `.gitignore`.
- Publishing this milestone does not authorize Phase 2 implementation.

