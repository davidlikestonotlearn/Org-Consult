"""Phase 2 API: validate an upload and start the simulated consulting DAG."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.runs import RunBusy, RunManager, WorkflowFactory
from app.scheduler import InvalidGraph
from app.validation import MAX_FILE_BYTES, SalesValidationError, validate_sales_csv
from app.workflows import simulated_sales_workflow


class AcceptedRun(BaseModel):
    run_id: str
    status: Literal["pending"] = "pending"
    row_count: int
    simulated: Literal[True] = True
    status_url: str
    logs_url: str


def create_app(
    *, log_root: Path = Path("runs"), workflow_factory: WorkflowFactory = simulated_sales_workflow
) -> FastAPI:
    manager = RunManager(log_root, workflow_factory)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        try:
            yield
        finally:
            await manager.shutdown()

    application = FastAPI(
        title="AI Consulting Analyst",
        description="Phase 2: a concurrent DAG with simulated agents. No AI, charts, or reports yet.",
        version="0.2.0",
        lifespan=lifespan,
    )
    application.state.run_manager = manager

    @application.post("/runs", response_model=AcceptedRun, status_code=202)
    async def start_run(file: Annotated[UploadFile, File(description="UTF-8 sales CSV")]) -> AcceptedRun:
        """Validate a CSV and admit one simulated workflow; no waiting queue."""
        try:
            content = await file.read(MAX_FILE_BYTES + 1)
            rows = await asyncio.to_thread(validate_sales_csv, content)
        except SalesValidationError as error:
            detail: dict[str, str | int] = {"message": error.message}
            if error.row is not None:
                detail["row"] = error.row
            if error.field is not None:
                detail["field"] = error.field
            raise HTTPException(status_code=error.status_code, detail=detail) from error
        finally:
            await file.close()
        try:
            record = await manager.submit(rows)
        except RunBusy as error:
            raise HTTPException(status_code=409, detail="A run is already active or the server is shutting down.") from error
        except InvalidGraph as error:
            raise HTTPException(status_code=500, detail="The configured workflow is invalid.") from error
        return AcceptedRun(
            run_id=record.run_id,
            row_count=record.row_count,
            status_url=f"/runs/{record.run_id}",
            logs_url=f"/runs/{record.run_id}/logs",
        )

    @application.get("/runs/{run_id}")
    async def get_run(run_id: str) -> dict:
        if run_id not in manager.records:
            raise HTTPException(status_code=404, detail="Unknown run ID.")
        return manager.snapshot(run_id)

    @application.get("/runs/{run_id}/logs")
    async def get_logs(run_id: str) -> dict:
        if run_id not in manager.records:
            raise HTTPException(status_code=404, detail="Unknown run ID.")
        return {"run_id": run_id, "events": list(manager.records[run_id].events)}

    return application


app = create_app()
